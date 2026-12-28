/**
 * Swarm Out service: tasks dispatched to Hives and the questions they wait on.
 *
 * Backend: /api/swarm-out (backend/routers/swarm_out.py). These routes never return
 * a Hive's address or password; every call goes through the local daemon.
 */
import type { LookFacts } from '../components/common/PageLooks';
import api from './api';
import { rowsOf, type RunsTable } from './runsTable';

/** Of the Project Agent a run went under, what a list reads (SwarmOutAgent has the rest). */
export interface SwarmOutRunAgent {
  brain: string;
  mode: string;
  profile: string;
  /** what comes back: an answer, a document, or commits (absent before run-spec r4) */
  returns?: 'answer' | 'document' | 'commits';
  /** how the dispatching agent chose to run it (absent before execution choice) */
  execution?: 'native' | 'pipeline' | string;
}

/** Of a run's result, what a list, a count or the history's figures read (SwarmOutResult has
 *  the rest and says what each means). */
export interface SwarmOutRunResult {
  ended: SwarmOutEnded;
  provisional?: boolean | null;
  ended_at: string | null;
  /** only when it is another time than ``ended_at`` */
  final_at?: string | null;
  active_s: number | null;
  active_partial?: boolean | null;
  turns?: number | null;
  tokens: SwarmOutResult['tokens'];
  cost_usd: number | null;
  cost_partial?: boolean | null;
  /** only the round that runs now */
  turn_spans?: { start: string | null; end: string | null }[] | null;
  /** only when it differs from how it was dispatched */
  execution_check?: SwarmOutResult['execution_check'];
  /** an older dispatch whose row names no Project Agent */
  project_agent?: { brain: string | null; mode: string | null; profile: string | null } | null;
  pipeline: { run_id: string | null; profile: string | null; audit: { dim: string; verdict: string | null }[] } | null;
  work: {
    /** the commits that came back, all repositories together */
    repos: { commits_total: number; unsealed?: boolean }[] | null;
    /** some file came back: not which */
    files: { kind: string }[];
    human: { answered_questions: number; said?: number | null };
  };
}

/** A run as the lists have it (backend core/swarm_out_answer ``list_row``). What only its own
 *  page shows is SwarmOutOpenRun's, read when it is opened (components/swarm-out/run/useWholeRun). */
export interface SwarmOutRun {
  dispatch_id: string;
  hive_id: string;
  hive: string;
  /** the alias of the machine it runs or ran on (backend core/hive_alias), as of this answer;
   *  null when it has none */
  hive_alias?: string | null;
  /** null when the Hive never named the session (the dispatch timed out) */
  session_id: string | null;
  title: string;
  sent_at: string;
  /** the Hive never named the session (the dispatch timed out): it may be running */
  session_unknown?: boolean;
  /** From the Hive's own report of the session (backend swarm_out.run_state), the one
   *  field every reader of "is it running / waiting" reads. "stopped" = not working
   *  now: the Host cannot tell finished from failed or stopped. "unknown": the Hive could
   *  not be asked, or the session was never named. */
  state: 'waiting' | 'running' | 'stopped' | 'unknown';
  /** why: e.g. waiting_input, question, preparing, idle, not_held, hive_stopped,
   *  hive_silent, hive_updating (the Hive is updating), no_session_id */
  state_reason: string;
  /** Where the run stands for the person, and the commands they can give in it, in
   *  their order (backend core/swarm_out_settle.derive; design
   *  docs/design/2026-10-31-swarm-out-run-review.md §1.2). The panel renders these and
   *  decides nothing itself. Absent for a dispatch from before Project Agents. */
  stage?: SwarmOutStage;
  actions?: SwarmOutAction[];
  /** why a run is stopped (no_session, start_failed: its session was refused before it
   *  started, no_result, hive_gone, nothing_to_land: a task
   *  that delivers commits came back with none, or how its result ended), or why it is
   *  closed (discarded, reverted, expired, hive_gone) */
  why?: string | null;
  settle?: SwarmOutSettle;
  /** A correction being sent on the run now, or its last failure while recent (backend
   *  core/swarm_out ``sending_of``, as of this answer); absent otherwise. */
  sending?: SwarmOutSending | null;
  /** How the run's session ended, written once by the first look that proved it (its own
   *  final result, or proof that no result will come: backend core/swarm_out_settle
   *  ``end_of``); a later machine state never changes it. Null or absent while that is
   *  not known, or for the turn a re-run started. ``state_reason`` stays the machine's
   *  state of the moment. */
  end?: SwarmOutEnd | null;
  /** not settled, and this Host removes its records within 3 days (bundles can no
   *  longer land after that) */
  cleanup_soon?: boolean;
  /** The run's decision funnel (backend core/swarm_out_record.funnel; design
   *  docs/design/2026-11-02-hive-run-decision-record.md): the gates passed and the one
   *  it is at. Absent from an older backend. */
  funnel?: SwarmOutRunFunnel;
  /** How many decisions the person made on the run (their commands, answers, what they
   *  said in its Hive tab); null for a record kept before the funnel. */
  person_decisions?: number | null;
  /** Each round of the run, in order (the dispatch row's ``rounds``, backend
   *  core/carriers/base.RunHandle): the execution surface it ran on. Absent or empty for
   *  a dispatch from before rounds were recorded. */
  rounds?: { carrier?: 'ec2' | 'agentcore' | 'ssh' | null; round?: number }[] | null;
  /** an AgentCore run's machine estimate: its session's billed seconds and dollars
   *  (backend core/machine_cost.agentcore_cost); null when it cannot be told; absent on
   *  an EC2 run (its Hive's hours are shared in the history view) */
  machine?: { seconds: number; usd: number } | null;
  /** The app session that dispatched it (its chat tab's session id, unchanged by
   *  self-healing); null or absent for a dispatch the person made from the Swarm Out
   *  panel. Kept when the run is handed over: who answers for it now is ``owner_session``. */
  dispatched_from?: string | null;
  /** The app session that answers for the run now (backend core/swarm_run.owner_of): the
   *  session that adopted it or was handed it (a new session in the Swarm Out tab), a
   *  Swarm Run child's lead-run owner, else ``dispatched_from``; null when no session
   *  does. Each chat tab lists the runs whose value is its session (Canvas Runs, the tab's
   *  runs mark: runsPoll.answersFor). Absent from an older backend. */
  owner_session?: string | null;
  /** The person has something to do on it now (an open ask, a wait that is theirs);
   *  null: no live session answers for the run, the older rules apply. */
  needs_person?: boolean | null;
  /** Swarm woke the session that answers for it again and again about this same state and
   *  nothing moved (backend core/swarm_out_wake.exhausted); it is woken once a day from
   *  then on. ``needs_person`` says apart whether it waits on the person. */
  stuck?: boolean;
  /** A Swarm Run's child (design docs/design/2026-10-31-swarm-run.md): the lead run it
   *  belongs to and the work package it carries. Its lead run takes or corrects it: the
   *  person's ``actions`` never hold accept or rerun. */
  parent_run?: string | null;
  wp?: string | null;
  /** A session dispatch plan's package (backend core/swarm_out_plans): the plan it belongs
   *  to; ``wp`` is the package. */
  plan?: string | null;
  /** A running pipeline task's stage, read on this host from its Hive's in-progress turn
   *  (backend core/swarm_out_live; at most every 90 s); null when not running or not
   *  read. Never guessed. */
  live_stage?: SwarmOutLiveStage | null;
  /** What the agent of a running task (native or pipeline) is doing, read on this host
   *  from its Hive's in-progress turn with the live stage; null when not running or not
   *  read. The Hive's words: shown as plain text, never as markdown or links. */
  live_now?: SwarmOutLiveNow | null;
  /** The Project Agent the task went under (this machine's own dispatch record; absent
   *  for a dispatch from before Project Agents). brain "General" = the Runner Agent. */
  project_agent?: SwarmOutRunAgent | null;
  /** How the run ended and what it did, as last read from its Hive (backend
   *  core/swarm_out_results.public). */
  result?: SwarmOutRunResult | null;
}

/** A run as its own page has it: the list's row and the rest (GET /swarm-out/runs/{id}). Until
 *  that was read, or when it cannot be, the page shows what the list's row says. */
export interface SwarmOutOpenRun extends SwarmOutRun {
  /** a finished run whose commits wait to land: one entry per repository; absent otherwise */
  standing?: SwarmOutStanding[];
  origin?: string;
  /** the repositories the task declared, with the directory each goes to on the Hive */
  repos?: { url: string; ref: string | null; dir: string; sha?: string | null; name?: string }[];
  /** the dispatching agent's one- or two-sentence summary of the task, for the card
   *  (backend swarm_out: whitespace collapsed, at most MAX_BRIEF_CHARS); absent for an
   *  older dispatch. Not the person's own words. */
  brief?: string | null;
  /** the outside object the task works on (a URL or `<kind>:<id>`, backend core/source_ref):
   *  the Host keeps one open run per value. Absent when the dispatch named none. */
  source_ref?: string | null;
  /** how the dispatch went, step by step (choosing a Hive, syncing, starting) */
  timings?: { step: string; seconds: number }[];
  result_status?: 'fetched' | 'pending' | 'failed' | 'not_applicable';
  /** why the last check failed: session_gone, hive_silent, http_502, ... */
  result_error?: string | null;
  result_checked_at?: string | null;
  /** a child: its lead run's commands on it (accept is variant ``child``); the backend
   *  checks a lead run's command against these */
  lead_actions?: SwarmOutAction[];
  project_agent?: (SwarmOutRunAgent & Partial<SwarmOutAgent>) | null;
  /** no reply text, no error message */
  result?: SwarmOutRunResult | SwarmOutResult | null;
  funnel?: SwarmOutOpenFunnel;
}

export interface SwarmOutLiveNow {
  /** the last line of the agent's newest text */
  text: string | null;
  /** its newest tool call, as the chat shows it (the tool's name, its object's first line) */
  tool: string | null;
  object: string | null;
  checked_at: string;
}

export interface SwarmOutLiveStage {
  run_id: string;
  stage: string;
  /** the run's planned stages, from its pipeline_run block; empty when not read */
  stages: string[];
  at: string | null;
  checked_at?: string;
}

/** One work package of a dispatch plan as the backend computed it now
 *  (core/dispatch_plan.derive): its layer, its state, the marks, its latest dispatch. */
export interface DispatchPlanPackage {
  wp: string;
  title: string;
  after: string[];
  layer: number;
  dispatches: number;
  sent: boolean;
  /** not sent: ready / waiting / upstream_closed; sent: sent (with its stage), done, closed */
  state: 'ready' | 'waiting' | 'upstream_closed' | 'sent' | 'done' | 'closed';
  stage?: string | null;
  dispatch_id?: string | null;
  waits_for?: string[];
  /** the repository paths or folders it expects to change (backend core/dispatch_plan.overlaps) */
  files?: string[];
  closed_upstream?: string[];
  /** the packages it waits for that were not done when it was sent */
  early?: string[];
  /** the packages it waits for that closed after it was sent */
  closed_later?: string[];
  /** ended on purpose (backend core/dispatch_plan.derive): its latest dispatch was
   *  discarded, or it waits behind packages that were; its state stays ``closed`` /
   *  ``upstream_closed``. A plan whose packages are all accepted or dropped is done. */
  dropped?: boolean;
  /** why: the discard's reason, or "upstream W2 dropped" */
  dropped_why?: string | null;
  /** from its latest send to its acceptance or close, or to now; null: not sent */
  seconds: number | null;
  task?: string;
  acceptance?: string;
  brain?: string;
  returns?: string;
  /** when its latest dispatch was accepted */
  done_at?: string | null;
  /** every dispatch of the package, in the log's order (backend
   *  core/swarm_out_plans.attempts: by id, never by title) */
  attempts?: DispatchPlanAttempt[];
}

/** One dispatch of a work package: its id, when it went out, where, its Swarm Out stage
 *  and when it was accepted or closed (null while open). */
export interface DispatchPlanAttempt {
  dispatch_id: string;
  sent_at: string | null;
  hive: string | null;
  stage: string | null;
  ended: string | null;
}

/** A dispatch plan (backend GET /swarm-out/plans): a session's (``kind`` plan) or a lead
 *  run's (``kind`` run, its id the run's). Everything is computed by the backend. */
export interface DispatchPlanView {
  kind: 'plan' | 'run';
  plan: string;
  title: string;
  owner: string | null;
  packages: DispatchPlanPackage[];
  layers: string[][];
  ready: string[];
  done: boolean;
  longest: { chain: { wp: string; seconds: number | null; state: string }[]; seconds: number };
  notes: string[];
  text: string;
  /** a lead run's plan kept before the cycle check: shown flat, saying why */
  error?: string;
  /** when the plan was last written (a session plan) */
  updated_at?: string | null;
  /** ``scope: 'all'``: the title of the session that answers for it (``owner``) */
  owner_title?: string | null;
}

/** The head of a Swarm Run's card (backend core/swarm_run.view). */
export interface SwarmRunView {
  run_id: string;
  project: string;
  title: string;
  profile: string | null;
  status: 'active' | 'paused' | 'completed' | 'abandoned' | 'failed' | string;
  stage: string;
  children: number;
  planned: number;
  /** the children's spend on Hives; null when the ledger has none (unknown, not 0) */
  children_cost_usd: number | null;
}

export type SwarmOutGateKey = 'review' | 'land' | 'judge';

/** One gate of the funnel: done, the one it is at (now), or waiting on the person. */
export interface SwarmOutGate {
  key: SwarmOutGateKey;
  state: 'done' | 'now' | 'person';
  by: 'agent' | 'person' | 'product' | null;
  at: string | null;
  /** land: the commit or the first file placed */
  ref: string | null;
  /** land: landed by hand (the person-only manual-landed route, or the agent's checked record) */
  hand?: boolean;
}

/** A landed result the dispatching agent handed to the person (backend
 *  swarm_out_record.ask_person). The text is the agent's own, never the Hive's. */
export interface SwarmOutAskPerson {
  state: 'open' | 'keep' | 'revert' | 'reverted';
  decide: string;
  judgment: string;
  why: string;
  landed: { commits: string[]; files: string[] };
  at?: string;
  answered_at?: string;
  note?: string;
}

/** Of a run's funnel, what a list reads: a run that is over has only the last gate it reached. */
export interface SwarmOutRunFunnel {
  gates: Pick<SwarmOutGate, 'key' | 'state'>[];
  current: SwarmOutGateKey | null;
  ask: Pick<SwarmOutAskPerson, 'state' | 'at'> | null;
  reruns: number;
}

/** The funnel on a run's page: who passed each gate and when, and what is asked of the person,
 *  once the whole run was read. */
export interface SwarmOutOpenFunnel extends SwarmOutRunFunnel {
  gates: (Pick<SwarmOutGate, 'key' | 'state'> & Partial<SwarmOutGate>)[];
  ask: (Pick<SwarmOutAskPerson, 'state' | 'at'> & Partial<SwarmOutAskPerson>) | null;
}

/** One decision on a run (backend core/swarm_out_record): who, when, which decision,
 *  their reason, and the facts this host saw then. */
export interface SwarmOutDecision {
  at: string;
  by: 'agent' | 'person' | 'product';
  session?: string | null;
  decision: string;
  why?: string;
  observed?: Record<string, unknown>;
  command?: string;
  request_id?: string;
  class?: string | null;
  pick?: string;
  asked?: string;
  commits?: string[];
  failed?: boolean;
  /** land: the person-only files the dispatching agent named as reviewed (checked from git) */
  reviewed?: string[];
}

/** ``closed``: discarded, reverted, expired or its Hive gone; which one is the row's
 *  ``why`` (design 2026-11-02-swarm-out-hive-deaths-diagnostics-states §3 S1). */
export type SwarmOutStage = 'running' | 'needs_answer' | 'awaiting' | 'stopped' | 'accepted' | 'closed';

/** Why a ``closed`` run is closed (its ``why``). */
export type SwarmOutClosedWhy = 'discarded' | 'reverted' | 'expired' | 'hive_gone';

export type SwarmOutCommand = 'accept' | 'rerun' | 'discard' | 'stop' | 'open_session' | 'answer'
  | 'keep' | 'revert';

/** One command on a run. ``variant``: accept ``land`` (land the commits that came
 *  back), ``manual`` (they cannot be taken as they are: "I landed it by hand"),
 *  ``verdict`` (pass on the answer or document); open_session ``read_only`` (accepted). */
export interface SwarmOutAction {
  key: SwarmOutCommand;
  primary: boolean;
  /** hint: not a command, a pointer to where the person acts (the wait card) */
  variant?: 'land' | 'manual' | 'verdict' | 'read_only' | 'hint';
}

export type SwarmOutEndReason = 'completed' | 'turn_limit' | 'stopped_by_agent' | 'stopped_by_person' | 'crashed'
  | 'carrier_expired' | 'hive_stopped' | 'lost';

/** ``end``: how and when the run's session ended (``at``: its result's end, or when no
 *  result could come any more). */
export interface SwarmOutEnd { reason: SwarmOutEndReason; at: string }

/** What still holds a run back from settling (``settle.why_not``); ``nothing_back``: a
 *  task that delivers commits came back with none (re-run or discard it). */
export type SwarmOutWhyNot = 'verdict' | 'nothing_back' | 'code' | 'files' | 'lessons';

/** A correction being sent (backend core/swarm_out ``sending_of``): the step it is in
 *  (``now``), the steps done with their seconds (the names "How it was sent" lists), and
 *  once it failed, the error. */
export interface SwarmOutSending {
  started_at: string;
  now: string | null;
  steps: { step: string; seconds: number }[];
  error: string | null;
  ended_at: string | null;
}

/** One open run of a session (backend GET /swarm-out/sessions/{id}/open-runs). */
export interface OpenRun {
  dispatch_id: string;
  title: string;
  /** a Swarm Run's part: it answers to the lead run's owner, never handed over */
  part_of_pipeline: boolean;
}

export interface SwarmOutSettle {
  /** unsealed: commits the Hive could not seal into a bundle (they exist only in its
   *  workspace: land them by hand, or discarding removes them); rejected: an older
   *  Host's record */
  code: 'none' | 'landed' | 'rejected' | 'waiting' | 'unsealed';
  /** what still holds it back from settling (files: a returned file not yet placed here) */
  why_not: SwarmOutWhyNot[];
  /** settled: the Hive was told to remove its workspace (released false: not yet, told
   *  again after a backoff; null: no Hive to tell) */
  settled: { at: string; outcome: 'passed' | 'abandoned' | 'gone' | 'expired' | 'reverted'; /** on its page */ released?: boolean | null } | null;
}

export type SwarmOutEnded = 'completed' | 'turn_limit' | 'error' | 'crashed' | 'paused' | 'no_terminal'
  | 'stopped' | 'restarted' | 'superseded' | 'gave_up' | 'no_record'
  /** the Hive's daemon stopped while the turn ran (recorded when it started again) */
  | 'daemon_stopped';

/** One declared repository: what the task changed against the version it pulled.
 *  In /runs the file and commit lists are empty (counts only) and url/ref/dir are
 *  null unless still URL-shaped; /result carries them. */
export interface SwarmOutRepoFact {
  url: string | null; ref: string | null; dir: string | null;
  present: boolean | null; origin_matches: boolean | null;
  base: string | null; head: string | null;
  commits: string[]; commits_total: number;
  files: { path: string; added: number | null; deleted: number | null }[];
  files_total: number; added: number; deleted: number; untracked: number;
  pushed: 'yes' | 'no' | 'nothing_to_push' | 'unknown';
  error: string | null;
  /** The Hive's commits as a bundle the host can take back: /result {key, sha256,
   *  size} or {key, error}; /runs {available} or {available: false, error}. */
  bundle?: { key?: string; sha256?: string; size?: number; error?: string; available?: boolean } | null;
  /** /runs: its Hive could not fetch the newest upstream, so the commits sit on where they started */
  upstream_unreached?: boolean;
}

/** Where a repository's returned commits sit against the branch they land on, as last fetched
 *  on this machine (backend core/return_ways.standing). */
export interface SwarmOutStanding {
  url: string;
  /** the commit they sit on, and the branch they land on */
  onto: string; branch: string;
  /** how many commits came after it; null: not known here */
  behind: number | null;
  /** how many files both sides changed; null: not known here */
  common_total: number | null;
  /** the first of them */
  common: string[] | null;
}

/** detail: /result only (null in /runs) */
export interface SwarmOutAuditRow { dim: string; verdict: string | null; detail: string | null }

/** GET /runs leaves out the parts of the record only the Hive needs (backend
 *  core/swarm_out_answer: the policies' text, the checks' commands): to read one here,
 *  take it off that list first. A check's id and how it went are in ``result.checks``. */
export interface SwarmOutAgent {
  brain: string;
  mode: string;
  revision: string;
  profile: string;
  /** only on a run dispatched before 2026-11-01 (a bundle is the one delivery there is) */
  delivery?: string;
  acceptance: string;
  /** what comes back: an answer, a document, or commits (absent before run-spec r4) */
  returns?: 'answer' | 'document' | 'commits';
  gates?: string[];
  /** how the dispatching agent chose to run it, and why (absent before execution choice) */
  execution?: 'native' | 'pipeline' | string;
  execution_why?: string;
}

/** ran: the run's test record or a Bash call ran the check's command and did not error;
 *  errored: its last such run errored; pre_existing: it errored, and run once more on
 *  the commit the task started from it errored there too (already failing on the base:
 *  it does not stop an agent landing); unknown: that run has no recorded result;
 *  not_seen: the Host found no record that ran it (a check run in a loop or a script is
 *  not seen: it is never "not run"); not_affected: the Hive's task_checks did not run it
 *  because the change touches no file under the directory the check is declared in
 *  (decided from git on the Hive, never by its agent); not_carried: the check belongs to a
 *  repository the task did not carry (it named the repositories it needs), so it was never
 *  sent: not a failure; no_build_dir: the Hive's task_checks did not run it because its
 *  repository has no build directory there (a build workspace provider builds it): not
 *  a result of the code. Never "passed". */
export type SwarmOutCheckStatus = 'ran' | 'errored' | 'pre_existing' | 'unknown' | 'not_seen' | 'not_affected' | 'not_carried' | 'no_build_dir';

export type SwarmOutExecutionDiff = 'made_a_run' | 'no_run' | 'other_profile' | 'other_run';

export interface SwarmOutResult {
  ended: SwarmOutEnded;
  /** may still change (no ending recorded after the last message, or paused) */
  provisional: boolean;
  /** the Hive wrote how the turn ended (false: a Hive version without that record) */
  outcome_recorded: boolean;
  /** some turn of the session has an outcome: this Hive records them */
  hive_records_outcomes: boolean;
  /** /runs: {code} ("other" unless a plain code); /result: {code, message} */
  error: { code: string | null; message?: string | null } | null;
  ended_at: string | null;
  turns: number;
  older_turns_not_read: boolean;
  /** Hive work: the sum of the rounds' own times (``turn_spans``), never the gaps between them */
  active_s: number | null;
  /** some turn had no CLI duration (stopped, crashed): its time is counted up to its end,
   *  so ``active_s`` is a lower bound (absent from an older backend) */
  active_partial?: boolean;
  /** each round, the latest last: when it started and ended (null while it runs), its own
   *  work time and who started it (absent from an older backend) */
  turn_spans?: { start: string | null; end: string | null; active_s: number | null;
    by: 'dispatch' | 'person' | 'agent' | 'wake' | null }[];
  /** when this result first came back final: a wait on whoever takes it counts from here
   *  (null before then, or on a record kept before it was recorded) */
  final_at?: string | null;
  /** every kind of token the run used: input not read from the cache, output, and the
   *  prompt cache's reads and writes. The cache fields are null on a record kept before
   *  they were counted: its total is not known. */
  tokens: { input: number; output: number; cache_read: number | null; cache_write: number | null } | null;
  /** the tokens are a lower bound: the usage ledger's rows for the run have not arrived
   *  (or caught up), and the record's own counts leave out sub-agents */
  tokens_partial?: boolean;
  /** the models the run's spend was on (registry short names, "other" for an unknown
   *  one), from the usage ledger; null before its rows arrive */
  models?: string[] | null;
  cost_usd: number | null;
  /** the cost may be short (a turn without a record, or older turns not read) */
  cost_partial: boolean;
  /** /result only: the last reply, whole */
  report?: string;
  report_chars: number;
  kinds: ('pipeline' | 'code' | 'files' | 'answer')[];
  work: {
    repos: SwarmOutRepoFact[] | null;
    /** repositories past what a task carries at most, counted (never dropped unsaid) */
    repos_omitted?: number;
    /** /runs: root null, repo null unless a plain name */
    changes: { root: string | null; repo: string | null; files: number; added: number; deleted: number; landed: string[] }[];
    /** /runs: kind only; /result: with the Hive path */
    /** ``local``: where the file is on this machine when it came back (core/hive_files);
     *  ``not_sealed``: why its Hive did not send it back (core/hive_files.NOT_SEALED) */
    files: { path?: string; local?: string; not_placed?: boolean; not_sealed?: string; kind: 'content' | 'knowledge' | 'external-diff' | 'external-nodiff' | 'other' }[];
    files_omitted: number;
    steps: { total: number; failed: number; agents: number; by_tool: Record<string, number> };
    /** the person in the loop: commands approved / denied, asks left unanswered,
     *  questions answered, and ``said``: every message they wrote in the session after
     *  the task (a re-run with a correction, or anything typed in the Hive tab; absent
     *  on a record kept before it was counted) */
    human: { approved: number; denied: number; unanswered: number; answered_questions: number; said?: number };
    /** waits the dispatching agent answered itself: its own decisions, not the person stepping in */
    host_handled?: number;
    /** messages the Host's agent sent the session (a lead run's corrections): never the person's */
    host_said?: number;
  };
  pipeline: { run_id: string | null; profile: string | null; status: string | null; landing: string | null;
    landed_sha: string | null; audit: SwarmOutAuditRow[] } | null;
  /** what was seen of the pages the run made or changed; a run's own row has only its counts, no `pages` */
  look?: (Partial<LookFacts> & { line?: string }) | null;
  dropped: number;
  /** from this machine's dispatch record (null for a dispatch without a Project Agent) */
  project_agent?: { brain: string | null; mode: string | null; profile: string | null; delivery: string | null } | null;
  checks?: { id: string; status: SwarmOutCheckStatus }[] | null;
  /** Brain gate refusals by gate ("error:<gate>": the gate could not run; "integrity":
   *  the gates were changed or unreadable); null: the Hive does not count them */
  gate_refusals?: Record<string, number> | null;
  /** a turn's refusal count was lost with its daemon (the Hive stopped mid-turn) */
  gate_refusals_partial?: boolean;
  /** older turns were not read: a check or refusal there is not seen */
  checks_partial?: boolean;
  /** the check statuses were inferred from the commands' text (the Hive keeps no
   *  record of its checks); absent from an older backend */
  checks_inferred?: boolean;
  /** The statuses are the Hive's own check record (scripts/task_checks), not proof. */
  checks_from_record?: boolean;
  /** did the run run the way it was dispatched to (backend execution_check; run-spec
   *  §4.2): ``not_yet`` while a pipeline task's run has not shown up; null for a row
   *  from before the choice was made per dispatch */
  execution_check?: { state: 'matches' | 'differs' | 'not_yet'; why: SwarmOutExecutionDiff | null } | null;
  /** the run's lessons (backend core/hive_lessons): how many the Hive holds, how many went
   *  to this machine's judge and what it decided; null: not a Project Agent run */
  lessons?: SwarmOutLessons | null;
}

export interface SwarmOutLessons {
  /** kept on this machine; not yet queued for this machine's CDF (it was unavailable:
   *  queued at the next check); accepted: some were queued (no one takes them, CDF
   *  design D13) */
  returned: number; pending: number; accepted: boolean;
  /** sent to this machine's judge, and what it decided */
  sent: number; written: number; rejected: number; judging: number;
  skipped: number; refused: number; error: string | null;
  /** the units not yet queued, as this machine's hashes (no Hive text) */
  digests?: string[];
}

/** A wait the agent that answers for the run answered itself (backend
 *  swarm_out_actor.host_answers): what was asked (the Hive's words, plain text), the
 *  option it picked and why. */
export interface SwarmOutHostAnswer {
  at: string | null;
  request_id: string | null;
  class: string | null;
  asked: string | null;
  pick: string | null;
  why: string | null;
}

/** The session that answers for a run, now (GET /swarm-out/runs/{id}/owner). */
export interface SwarmOutOwner {
  session_id: string;
  title: string | null;
  /** it is the Swarm Out tab's own session */
  hub: boolean;
  /** a turn or a background task of it is going */
  busy: boolean;
  /** it stopped at a question or an approval only the person answers */
  waiting_input: boolean;
  /** the first line of the last text it wrote (about anything it does, not this run) */
  said: string | null;
  said_at: string | null;
  /** SwarmAI handed the run to it because the session before it had gone quiet */
  handed_over: { at: string | null; from_session: string | null } | null;
}

/** One repository's commits as this machine keeps them, once they were taken back. */
export interface SwarmOutReviewState {
  url: string;
  key: string;
  tip: string;
  /** the paths to read with care (the repository's protected paths) */
  protected_files: string[];
  status: SwarmOutReturn['status'];
}

/** The whole kept record of one run (GET /swarm-out/runs/{id}/result). */
export interface SwarmOutResultRecord {
  dispatch_id: string;
  record: { result: SwarmOutResult | null; fetch_error: string | null; checked_at: string | null;
    fetched_at: string | null } | null;
  /** an older backend sends none */
  host_answers?: SwarmOutHostAnswer[];
  /** every decision on the run, oldest first (an older backend sends none) */
  decisions?: SwarmOutDecision[];
  ask_person?: SwarmOutAskPerson | null;
  /** the repositories already taken back (an older backend sends none) */
  reviews?: SwarmOutReviewState[];
}

export interface SwarmOutQuestion {
  question: string;
  header: string;
  multiSelect: boolean;
  options: { label: string; description: string }[];
}

/** One option of a pipeline run's decision (the run's DC-1 options). */
export interface SwarmOutDecisionOption {
  id: string;
  choice: string;
  consequence: string;
  reversible: boolean;
  risk: 'low' | 'high';
}

export type SwarmOutWaitPhase = 'waiting' | 'sent' | 'taken' | 'refused' | 'gone';
export type SwarmOutRefusalReason = 'no_option' | 'changed' | 'too_long' | 'run_refused' | 'not_recorded'
  | 'not_host_class' | 'other';

export interface SwarmOutAsk {
  /** decision: a pipeline run on the Hive waits on a person's pick (open while the run waits) */
  kind: 'question' | 'approval' | 'decision';
  hive: string;
  hive_id: string;
  session_id: string;
  request_id: string;
  asked_at: string;
  questions?: SwarmOutQuestion[];
  tool_name?: string;
  command?: string;
  reason?: string;
  /** the command (or a decision's text) was longer than the card shows: it cannot be approved or answered here */
  truncated?: boolean;
  /** what the card shows; an approval sends it back (the Hive delivers only on a match) */
  shown_sha256?: string;
  /** the dispatch this ask belongs to, or null for a session this Host did not send */
  dispatch_title?: string | null;
  /** a dispatch of this Hive whose session was never named, which may own this ask */
  possible_dispatch_title?: string | null;
  /** the Hive refused the answer given (it did not match what was waiting): not delivered */
  refused?: boolean;
  /** what the wait is about, as the Hive's gate said (design 2026-10-31-hive-approvals):
   *  the agent that answers for the run answers question / decision / hive_local /
   *  run_authorization itself; null from a Hive too old to say (the person's) */
  approval_class?: string | null;
  /** answered: by the person, or by the agent that answers for the run (its own decision) */
  answered_by?: 'person' | 'host';
  /** where the wait is (design 2026-10-31-swarm-out-single-loop-fixes §2.1): ``asks``
   *  holds waiting and refused, ``answered`` holds sent, taken and gone */
  phase?: SwarmOutWaitPhase;
  /** refused: why the Hive did not use the answer (a code; the Host words it) */
  refused_reason?: SwarmOutRefusalReason;
  /** what the person chose (from the Host's own answer file) */
  chosen?: string;
  /** answered: the question (a decision's or a question's) or an approval's command */
  question_text?: string;
  answered_at?: string;
  /** questions / options the Host did not list */
  omitted?: { questions: number; options: number };
  /** decision: the run, its question, why the evidence was not enough, its options */
  run_id?: string;
  question?: string;
  why?: string;
  options?: SwarmOutDecisionOption[];
}

export interface SwarmOutRuns {
  runs: SwarmOutRun[];
  asks: SwarmOutAsk[];
  /** the waits answered from here (sent, taken, gone), for the cards' one line; absent
   *  from an older backend */
  answered?: SwarmOutAsk[];
  errors: string[];
  /** tasks refused at intake, all time (dispatch-center §2.3); ``private``: of them,
   *  because they need a private network. null: unreadable; absent: older backend */
  refusals?: { total: number; private: number } | null;
  /** what the machines cost (backend core/machine_cost): the EC2 Hives' on periods and
   *  prices, AgentCore's size and prices. null: unreadable; absent: older backend */
  machines?: SwarmOutMachines | null;
  /** names what this answer says: sent back as ``known``, the next answer is only what
   *  changed since (backend core/swarm_out_answer). Absent: older backend, always whole */
  token?: string;
}

/** The answer as it travels: its rows are a table (./runsTable). */
type SwarmOutRunsWire = Omit<SwarmOutRuns, 'runs'> & { table: RunsTable };
/** An answer to ``known``: nothing changed, or the rows that did, with every run's id in order. */
type SwarmOutRunsDelta = { token: string; unchanged: true }
  | (Omit<SwarmOutRuns, 'runs'> & { since: string; ids: string[]; changed: RunsTable });

/** A whole answer with its rows. One that carries them as a list (an older backend) as it is. */
function wholeRuns(got: SwarmOutRuns | SwarmOutRunsWire): SwarmOutRuns {
  if (!('table' in got)) return got;
  const { table, ...rest } = got;
  return { ...rest, runs: rowsOf(table) };
}

/** The whole answer from *base* (the one whose token was sent) and what changed since; null
 *  when they do not fit together (a row neither has): the caller asks for the whole one. A
 *  row that did not change stays the same object. */
export function mergeRuns(base: SwarmOutRuns, got: SwarmOutRuns | SwarmOutRunsWire | SwarmOutRunsDelta): SwarmOutRuns | null {
  if ('unchanged' in got) return got.token === base.token ? base : null;
  if (!('changed' in got)) return wholeRuns(got);
  if (got.since !== base.token) return null;
  const { since: _since, ids, changed, ...rest } = got;
  const by = new Map(base.runs.map((r) => [r.dispatch_id, r]));
  // a backend from before the table sends the rows themselves
  for (const r of Array.isArray(changed) ? changed as SwarmOutRun[] : rowsOf(changed)) by.set(r.dispatch_id, r);
  const runs = ids.map((id) => by.get(id));
  return runs.every((r): r is SwarmOutRun => !!r) ? { ...rest, runs } : null;
}

/** the last runs answer, what ``known`` stands for */
let heldRuns: SwarmOutRuns | null = null;

/** One EC2 Hive's record: its on periods ([start, end] ISO times) since ``recorded_since``,
 *  read from EC2 every 10 minutes. ``hourly_usd`` null: no price for its instance type. */
export interface SwarmOutEc2Power {
  hive_id: string;
  name: string | null;
  instance_type: string | null;
  hourly_usd: number | null;
  recorded_since: string;
  on: [string, string][];
}

export interface SwarmOutMachines {
  ec2: SwarmOutEc2Power[];
  agentcore: { vcpu: number; memory_gib: number; idle_timeout_s: number; usd_per_vcpu_hour: number; usd_per_gib_hour: number };
  /** the prices are estimates */
  estimate: boolean;
}

/** What a running Hive's process table says now (backend core/hive_pids.summary, from the
 *  `proc_table` its Hive reports with each probe). `in_use` and `limit` are the pair nearest
 *  its limit: the cgroup's pids.current / pids.max, or the threads / the kernel's pid_max. */
export interface HivePids {
  processes: number;
  zombies: number;
  threads: number;
  pid_max: number | null;
  pids_max: number | null;
  pids_current: number | null;
  in_use: number;
  limit: number | null;
  read_at: number;
  pids_per_h: number | null;
  zombies_per_h: number | null;
  hours_left: number | null;
  /** why it is degraded (it takes no new task), null when it is not */
  degraded: 'zombies_growing' | 'pids_running_out' | null;
  /** Swarm's restarts of it for its PIDs in the last day */
  recycles: number;
  /** how many more Swarm makes by itself now (0: none until `recycle_again_at`) */
  recycles_left: number;
  /** with none left: when Swarm may restart it again (Unix seconds); null otherwise */
  recycle_again_at: number | null;
}

export interface SwarmOutHive {
  name: string;
  /** the short name the person gave the machine (backend core/hive_alias), shown in place of
   *  its name (components/swarm-out/where machineName); null when it has none */
  alias?: string | null;
  status: string;
  region: string | null;
}

/** One Hive in the panel's fleet: names, status and the load a running one reports
 *  (null when it is not running, or did not answer). Never an address or credential. */
export interface SwarmOutFleetHive extends SwarmOutHive {
  version: string | null;
  instance_type: string | null;
  /** null for a Hive that is not running */
  reachable: boolean | null;
  /** every session streaming on the Hive (its own jobs and web sessions too) */
  streaming: number | null;
  /** a new task would queue: the Hive's memory is under critical pressure */
  saturated: boolean | null;
  /** the Hive's memory in use, 0-100; null when unknown (or an older Hive) */
  memory_percent: number | null;
  /** the execution surface: 'ec2' (a Hive), 'agentcore' (Elastic Workers) or 'ssh' (a
   *  machine of the person's own, backend core/carriers/ssh) */
  carrier?: 'ec2' | 'agentcore' | 'ssh';
  /** an SSH machine's latest SSH certificate end (Unix seconds); null otherwise or when it
   *  has none */
  cert_valid_until?: number | null;
  /** an SSH machine's own reason it takes no task (backend core/carriers/ssh.shown_reason):
   *  its disk nearly full, its Hive restarting in a loop, its certificate files there but
   *  none usable, the sign-in its private tasks need lapsed there (`signin_expired`), or no SSH
   *  certificate file there at all (`cert_missing`): for those two, general tasks still go to it;
   *  for any running Hive, its process table heading for PID exhaustion (backend core/hive_pids);
   *  null otherwise */
  blocked?: 'disk_full' | 'crash_loop' | 'cert_unreadable' | 'pid_exhaustion' | 'signin_expired' | 'cert_missing' | null;
  /** its process table now; null when not running or not reported (an older Hive) */
  pids?: HivePids | null;
}

export interface SwarmOutFleet {
  hives: SwarmOutFleetHive[];
  running: number;
}

/** One repository's commits taken back and checked on this machine (backend
 *  core/hive_return.prepare): what the person reviews before they land. Commit
 *  subjects are the Hive's text, shown as data. */
export interface SwarmOutReturn {
  key: string;
  tip: string;
  base: string;
  ref: string;
  branch: string;
  files: { path: string; added: number | null; deleted: number | null; protected: boolean }[];
  files_total: number;
  protected_files: string[];
  commits: { sha: string; subject: string }[];
  /** the checkout has uncommitted edits: landing may refuse if they touch these files */
  checkout_dirty?: boolean;
  /** this machine's branch rewrote the commit the Hive built on: the commits shown were
   *  replayed onto its equivalent (``to``, the same change) and are what lands; ``differs``:
   *  the paths where the two bases' trees differ (at most 50; ``differs_total`` counts all) */
  base_mapped?: { from: string; to: string; differs?: string[]; differs_total?: number };
  /** ``taken_back``: the commits are kept on this machine but do not build on its branch
   *  (the base they built on was rewritten here: ``no_equivalent``, or they do not replay
   *  onto its equivalent ``to``: ``replay_refused``); they are not landed from here, only
   *  by hand, re-run or discarded. ``next``: the backend's answer for the agent */
  status: 'prepared' | 'taken_back' | 'landed' | 'rejected';
  base_rewritten?: { reason: 'no_equivalent' | 'replay_refused'; from: string; to?: string; why?: string };
  next?: string;
}

/** One changed file of a prepared review, both versions (backend
 *  core/hive_return.file_versions): read from this machine's git objects. ``base`` /
 *  ``tip`` null: the file does not exist on that side (added / deleted), or it is
 *  binary or too large to show (no content then). The text is the Hive's: data only. */
export interface SwarmOutFileVersions {
  path: string;
  base_sha: string;
  tip_sha: string;
  base: string | null;
  tip: string | null;
  base_exists: boolean;
  tip_exists: boolean;
  binary: boolean;
  too_large: boolean;
}

/** Every command the App sends on a run is the person's: the backend limits a command
 *  that does not say so as an agent's (core/swarm_out_actor). */
const PERSON = 'person';

/** Asked by every reader of the runs, on any page: Swarm Out's own reads, background elsewhere. */
const SWARM_OUT = ['swarm-out'] as const;
const runPath = (dispatchId: string, tail = '') => `/swarm-out/runs/${encodeURIComponent(dispatchId)}${tail && `/${tail}`}`;

export const swarmOutService = {
  async returnPrepare(dispatchId: string, url: string): Promise<SwarmOutReturn> {
    const { data } = await api.post(`/swarm-out/runs/${encodeURIComponent(dispatchId)}/return/prepare`, { url, by: PERSON });
    return data as SwarmOutReturn;
  },
  /** Both versions of one file the prepared review lists (409: not taken back yet). */
  async returnFile(dispatchId: string, url: string, path: string): Promise<SwarmOutFileVersions> {
    const { data } = await api.get(runPath(dispatchId, 'return/file'), { params: { url, path } });
    return data as SwarmOutFileVersions;
  },
  async returnLand(dispatchId: string, key: string, tip: string):
  Promise<{ landed: boolean; head: string | null; into: string | null }> {
    const { data } = await api.post(`/swarm-out/runs/${encodeURIComponent(dispatchId)}/return/land`,
      { key, tip, by: PERSON });
    return data as { landed: boolean; head: string | null; into: string | null };
  },
  /** Accept: the person's pass on the result that ended at `endedAt` (the one shown). */
  async accept(dispatchId: string, endedAt: string): Promise<void> {
    await api.post(runPath(dispatchId, 'verdict'), { value: 'pass', note: '', ended_at: endedAt, by: PERSON });
  },
  /** Accept commits that cannot be taken as they are: the person landed them by hand. */
  async manualLanded(dispatchId: string): Promise<void> {
    await api.post(runPath(dispatchId, 'manual-landed'), { by: PERSON });
  },
  /** Re-run with a correction: the text goes into the run's own Hive session (or a new
   *  round). Resolves once the Hive took it: about a minute for a new round. */
  async rerun(dispatchId: string, text: string): Promise<void> {
    await api.post(runPath(dispatchId, 'rerun'), { text, by: PERSON });
  },
  /** The correction being sent on the run now (its step), or its last failure; null. */
  async rerunSending(dispatchId: string): Promise<SwarmOutSending | null> {
    const { data } = await api.get(runPath(dispatchId, 'sending'));
    return ((data as { sending?: SwarmOutSending | null })?.sending) ?? null;
  },
  /** The person's answer to a landed result the agent handed over: keep it, or have
   *  the agent revert it. */
  async answerAsk(dispatchId: string, pick: 'keep' | 'revert', note: string): Promise<void> {
    await api.post(runPath(dispatchId, 'ask-person/answer'), { pick, note });
  },
  /** Stop the run's current turn; its session and workspace stay. */
  async stop(dispatchId: string): Promise<void> {
    await api.post(runPath(dispatchId, 'stop'), { by: PERSON });
  },
  /** New session in the Swarm Out tab, or the person closing the tab of (or deleting) a session that
   *  still answers for runs (``reason``): the old session's open runs answer to the new
   *  one (the daemon moves only the same person's runs). */
  async handOver(fromSession: string, toSession: string,
    reason: 'new_session' | 'tab_closed' | 'session_deleted' = 'new_session'): Promise<{ moved: string[] }> {
    const { data } = await api.post('/swarm-out/sessions/hand-over',
      { from_session: fromSession, to_session: toSession, reason });
    return data as { moved: string[] };
  },
  /** The Swarm Out session the backend started while the Swarm Out tab had none (backend
   *  core/swarm_hub: it sends Swarm's own Needs You items there), not yet shown in a tab;
   *  null when there is none. */
  async hub(): Promise<{ sessionId: string | null }> {
    const { data } = await api.get('/swarm-out/hub');
    const sid = (data as { session_id?: unknown })?.session_id;
    return { sessionId: typeof sid === 'string' && sid ? sid : null };
  },
  /** The Swarm Out tab takes that session (the person's only): resolves once the backend
   *  recorded it as shown; rejects (409) when it is no longer the one waiting. */
  async adoptHub(sessionId: string): Promise<void> {
    await api.post('/swarm-out/hub/adopt', { session_id: sessionId });
  },
  /** The Hive runs *sessionId* answers for that have not settled (backend
   *  core/swarm_out_actor.open_runs_of): what a tab close or a session delete is judged
   *  by, and what the delete route refuses on. */
  async openRuns(sessionId: string): Promise<{ runs: OpenRun[] }> {
    const { data } = await api.get(`/swarm-out/sessions/${encodeURIComponent(sessionId)}/open-runs`);
    return data as { runs: OpenRun[] };
  },
  /** Discard the run: stopped, closed, its Hive workspace removed. Final. */
  async discard(dispatchId: string, note: string): Promise<{ discarded: boolean; stopped: boolean | null }> {
    const { data } = await api.post(runPath(dispatchId, 'discard'), { note, by: PERSON });
    return data as { discarded: boolean; stopped: boolean | null };
  },
  /** Every Hive with its load: what the panel's fleet and free slots read. No address
   *  or credential (the rows are built from an allow-list of keys). */
  async fleet(): Promise<SwarmOutFleet> {
    const { data } = await api.get('/swarm-out/fleet', { background: SWARM_OUT });
    return data as SwarmOutFleet;
  },

  /** Every dispatched run, as the lists show it. The answer is nearly always the one before, so
   *  only what changed since the last one is fetched (``mergeRuns``). */
  async runs(): Promise<SwarmOutRuns> {
    const base = heldRuns;
    let data: SwarmOutRuns | null = null;
    if (base?.token) {
      const got = await api.get('/swarm-out/runs', { params: { table: true, known: base.token }, background: SWARM_OUT });
      data = mergeRuns(base, got.data as SwarmOutRunsWire | SwarmOutRunsDelta);
    }
    data ??= wholeRuns((await api.get('/swarm-out/runs', { params: { table: true }, background: SWARM_OUT })).data as SwarmOutRuns | SwarmOutRunsWire);
    heldRuns = data;
    return data;
  },
  /** One run with everything its page shows. */
  async run(dispatchId: string, signal?: AbortSignal): Promise<SwarmOutOpenRun> {
    const { data } = await api.get(runPath(dispatchId), { signal });
    return data as SwarmOutOpenRun;
  },
  /** The dispatch plans of a session (``session``), of a lead run (``run``), one plan by
   *  its id (``plan``: a plan card in a chat), or every plan of this person on this Host
   *  (``scope: 'all'``, the Swarm Out panel). */
  async plans(q: { session?: string; run?: string; plan?: string; scope?: 'all' }): Promise<DispatchPlanView[]> {
    const { data } = await api.get('/swarm-out/plans', { params: q, background: SWARM_OUT });
    return ((data as { plans?: DispatchPlanView[] })?.plans ?? []);
  },
  /** A Swarm Run's head: its lead run, its children's count and spend. */
  async swarmRun(runId: string): Promise<SwarmRunView> {
    const { data } = await api.get(`/swarm-out/swarm-runs/${encodeURIComponent(runId)}`);
    return data as SwarmRunView;
  },
  /** Stop a whole Swarm Run: every child still running and the lead run's turn. */
  async stopSwarmRun(runId: string): Promise<{ stopped: string[]; not_stopped: string[]; lead_turn_stopped: boolean }> {
    const { data } = await api.post(`/swarm-out/swarm-runs/${encodeURIComponent(runId)}/stop`, { by: PERSON });
    return data as { stopped: string[]; not_stopped: string[]; lead_turn_stopped: boolean };
  },

  /** One run's whole kept result, with the Hive's reply: the panel's card only. */
  async result(dispatchId: string): Promise<SwarmOutResultRecord> {
    const { data } = await api.get(`/swarm-out/runs/${encodeURIComponent(dispatchId)}/result`);
    return data as SwarmOutResultRecord;
  },

  /** The session that answers for the run, now; null when none does (or it is gone). An
   *  older backend has no such route (404). */
  async owner(dispatchId: string): Promise<SwarmOutOwner | null> {
    const { data } = await api.get(runPath(dispatchId, 'owner'));
    return (data as { owner?: SwarmOutOwner | null })?.owner ?? null;
  },

  /** Check one run's Hive now. */
  async refresh(dispatchId: string): Promise<{ result: SwarmOutResult | null; result_error: string | null }> {
    const { data } = await api.post(`/swarm-out/runs/${encodeURIComponent(dispatchId)}/refresh`);
    return data as { result: SwarmOutResult | null; result_error: string | null };
  },

  async answer(ask: SwarmOutAsk, body: { answers?: Record<string, string>; decision?: 'approve' | 'deny'; option_id?: string }): Promise<void> {
    const seg = [ask.hive_id, ask.session_id, ask.request_id].map(encodeURIComponent);
    // an approval and a decision name what the card showed (the Hive delivers only on a match)
    const payload = ask.kind === 'approval' || ask.kind === 'decision' ? { ...body, shown_sha256: ask.shown_sha256 } : body;
    await api.post(`/swarm-out/asks/${seg[0]}/${seg[1]}/${seg[2]}/answer`, payload);
  },
};
