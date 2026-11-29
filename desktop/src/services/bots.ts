/**
 * Bots API client (backend routers/bots.py; design docs/design/2026-11-27-bots.md).
 *
 * Reads: the Bot list, one Bot's page (definition, goal, policy, acceptance, status, its
 * ledger summary, open loops, its watch list and its weekly report) and every Brain's
 * visibility mark. Changes (policy, goal, the watch list, accept, closing what the Bot
 * asked or an open loop, pause/resume, a Brain's visibility) carry X-Swarm-User-Action;
 * the backend also checks
 * that the caller is this desktop app, not a process SwarmAI started.
 *
 * Types mirror the backend's JSON in snake_case.
 */
import api from './api';

export type BotState = 'not_started' | 'paused' | 'failing' | 'idle';
export type Visibility = 'internal-ok' | 'owner-only';

export interface BotCard {
  id: string;
  name: string;
  keeps: string;
  status: BotState;
  status_reason: string;
  runtime: string;
  last_wake_at: string | null;
  open_escalations: number;
}

export interface WakeAction {
  action: string;
  thread: string | null;
  verdict: 'allow' | 'hold' | 'refuse';
  reason: string;
  result: string;
}

export interface WakeRecord {
  wake: string;
  at: string;
  trigger?: { kind: string; value: string };
  outcome: 'quiet' | 'done' | 'failed';
  reason?: string;
  actions?: WakeAction[];
  threads?: Array<{ thread: string; input: string; external: boolean }>;
  measures?: Record<string, number | null>;
}

export interface BotPolicy {
  read: { brains: 'all' | string[]; personal: string[] };
  act: Record<string, 'auto' | 'person'>;
  escalate: string[];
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

/** The last 7 days of the Bot's ledger (backend core/bots/report.py). */
export interface WeeklyReport {
  days: number;
  since: string;
  wakes: { quiet: number; done: number; failed: number };
  threads: number;
  actions: Record<string, { allow: number; hold: number; refuse: number }>;
  drafts: number;
  messages: number;
  digests: number;
  measures: Record<string, { first: number; last: number; n: number }>;
}

export interface BotDetail extends BotCard {
  definition: {
    inputs: string[];
    triggers: Array<{ kind: string; value: string }>;
    measures: string[];
    report: string;
    problems: string[];
  };
  goal: { said: string; source: string; at: string } | null;
  policy: BotPolicy | null;
  accepted: { sop_sha: string | null; at: string | null; scripts: Record<string, string> };
  paused: boolean;
  watch?: WatchList;
  report?: WeeklyReport | null;
  summary: {
    last_wakes: WakeRecord[];
    measures: Record<string, Array<{ at: string; value: number }>>;
    last_measures: Record<string, number | null>;
    failure_streak: number;
    open_items: Array<{ item: string; thread: string; what: string; due: string }>;
    open_escalations: Array<{ escalation: string; asks: string; summary: string; at: string }>;
  };
  proposals: Array<{ id: string; kind: string; at: string; text: string; sha: string }>;
  /** What the person promised and what they wait for, oldest first. */
  open_loops: { promised: OpenLoop[]; waiting: OpenLoop[] };
}

const enc = encodeURIComponent;
const ua = (action: string) => ({ headers: { 'X-Swarm-User-Action': `bots-${action}` } });

export const botsService = {
  async list(): Promise<BotCard[]> {
    const data = (await api.get('/bots')).data;
    return Array.isArray(data) ? (data as BotCard[]) : [];
  },
  async detail(id: string): Promise<BotDetail> {
    return (await api.get<BotDetail>(`/bots/${enc(id)}`)).data;
  },
  async setPaused(id: string, paused: boolean): Promise<BotCard> {
    return (await api.post<BotCard>(`/bots/${enc(id)}/${paused ? 'pause' : 'resume'}`, null, ua(paused ? 'pause' : 'resume'))).data;
  },
  async setGoal(id: string, said: string): Promise<void> {
    await api.put(`/bots/${enc(id)}/goal`, { said }, ua('goal'));
  },
  async setPolicy(id: string, policy: unknown): Promise<void> {
    await api.put(`/bots/${enc(id)}/policy`, { policy }, ua('policy'));
  },
  async setWatch(id: string, watch: WatchList): Promise<void> {
    await api.put(`/bots/${enc(id)}/watch`, watch, ua('watch'));
  },
  /** Accept the SOP and measure scripts as they are, or a proposed SOP: then *sha* is the
   *  hash of the text the page showed, and only that text is accepted. */
  async accept(id: string, proposal?: { id: string; sha: string }): Promise<void> {
    await api.post(`/bots/${enc(id)}/accept`,
      proposal ? { proposal_id: proposal.id, proposal_sha: proposal.sha } : {}, ua('accept'));
  },
  /** The person answered (or dismissed) what the Bot asked. */
  async closeEscalation(id: string, escalation: string, why: 'answered' | 'dismissed' = 'answered'): Promise<void> {
    await api.post(`/bots/${enc(id)}/escalations/${enc(escalation)}/close`, { why }, ua('close'));
  },
  /** The person closed an open loop (done, or not needed any more). */
  async closeLoop(id: string, item: string, why: 'done' | 'not needed' = 'done'): Promise<void> {
    await api.post(`/bots/${enc(id)}/loops/${enc(item)}/close`, { why }, ua('loop'));
  },
  async brainVisibility(): Promise<Record<string, Visibility>> {
    const data = (await api.get<{ brains?: Record<string, Visibility> }>('/bots/brain-visibility')).data;
    return data?.brains ?? {};
  },
  async setBrainVisibility(brain: string, visibility: Visibility): Promise<void> {
    await api.put(`/bots/brain-visibility/${enc(brain)}`, { visibility }, ua('visibility'));
  },
};
