/**
 * Bots API client (backend routers/bots.py; design docs/design/2026-11-27-bots.md).
 *
 * Reads: the Bot list (each card's status with its reason code and what waits for the person), one Bot's page (definition,
 * goal, acceptance, the SOP as it is now with its hash, status, what is open in its ledger,
 * open loops and its watch list), its wakes by page and its weekly report.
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
  /** Bots that are a channel of another one now: the old id to the Bot that has it (a plugin's
   *  `FORMER`), so an old link still opens something */
  former?: Record<string, string>;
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

export interface WakeRecord {
  wake: string;
  at: string;
  trigger?: { kind: string; value: string };
  outcome: 'quiet' | 'done' | 'failed';
  reason?: string;
  /** what it decided, and a row for each thing a plugin's own work did */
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
}

/** The last 7 days of the Bot's ledger (backend core/bots/report.py). */
export interface WeeklyReport {
  wakes: { quiet: number; done: number; failed: number };
  drafts: number;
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

export interface BotDetail extends BotCard {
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
  records_changed?: string[];
  /** The accepted SOP whole, only when the acceptance is one of those records. */
  accepted_sop?: string | null;
  /** bot.yaml whole, only when the definition is one of those records. */
  definition_text?: string | null;
  /** The SOP as it is on disk now, with the hash Accept sends back (a file changed since
   *  the page was read is refused). null: cannot be read. */
  current?: { sop: { text: string | null; sha: string | null } };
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

/** What the person accepts: the SOP by the hash of the text shown, and what a Bot plugin adds
 *  (`BotPlugin.accepts`). */
export type Accepted = { sop_sha: string } & Record<string, string>;

const enc = encodeURIComponent;

export const botsService = {
  async roster(): Promise<Roster> {
    const d = (await api.get<Partial<Roster>>('/bots/roster')).data;
    const rows = Array.isArray(d?.bots) ? d.bots : [];
    return { bots: rows.map((r) => ({ ...r, waits: r.waits ?? {}, fresh: r.fresh ?? 0 })),
      channels_readable: d?.channels_readable !== false, former: d?.former ?? {} };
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
   *  proposed SOP by the hash of its text (what a plugin
   *  accepted with the SOP before stays). The backend refuses (409) when it is not what was shown. */
  async accept(id: string, shown: Accepted | { proposal: { id: string; sha: string } }): Promise<void> {
    const { proposal } = shown;
    await api.post(`/bots/${enc(id)}/accept`, typeof proposal === 'object' ? { proposal_id: proposal.id, proposal_sha: proposal.sha } : shown);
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
  async enable(id: string, body: Accepted & { goal: string; goal_from: 'chat' | 'typed'; definition_sha: string }): Promise<void> {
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
};
