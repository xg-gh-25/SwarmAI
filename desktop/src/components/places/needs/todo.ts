/**
 * todo — what the person's own list knows about a ToDo. Pure.
 *
 * Its state is derived from (status, reviewState, dispatched_*), a closed state before a
 * hand-over (one handed over and then confirmed is Completed). In this order:
 *   Cancelled   status cancelled or deleted, or a review the person rejected (the backend
 *               closes it and makes a new one: this one was not done)
 *   Completed   status handled, or a confirmed review
 *   To Confirm  open, and something other than the person said it is done: it waits for their
 *               Confirm or Reopen, as something to decide
 *   In Progress handed over (to Swarm Out, a chat tab), or being discussed
 *   Pending     everything else (pending / overdue)
 *
 * @exports TodoStatusLabel, deriveStatus, isDone, isSettled, withSwarmOut, canDoInTab,
 *   TodoWait, waitOf, sourceLabel, mergeRows, orderOpen, settledWithin, dueDay, dueState, endOfDay, mergeWorkPacket
 */
import type { ToDo, ToDoSourceType } from '../../../types/todo';
import { parseWorkPacket, type WorkPacket } from '../../layout/todoWorkPacket';

export type TodoStatusLabel = 'Pending' | 'In Progress' | 'To Confirm' | 'Completed' | 'Cancelled';

const PRIORITY_RANK: Record<ToDo['priority'], number> = { high: 0, medium: 1, low: 2, none: 3 };

/** The name shown for each source. Exhaustive: a value added to ToDoSourceType without a name
 *  here fails the typecheck. */
const SOURCE_LABEL_KEY: Record<ToDoSourceType, string> = {
  manual: 'ui.NeedsPage.source_manual',
  email: 'ui.NeedsPage.source_email',
  slack: 'ui.NeedsPage.source_slack',
  meeting: 'ui.NeedsPage.source_meeting',
  integration: 'ui.NeedsPage.source_integration',
  chat: 'ui.NeedsPage.source_chat',
  ai_detected: 'ui.NeedsPage.source_ai_detected',
};

/** The name of a source. A value this build does not know (a newer backend) shows as it is. */
export function sourceLabel(t: (key: string) => string, source: ToDoSourceType): string {
  const key = SOURCE_LABEL_KEY[source];
  return key ? t(key) : source;
}

export function deriveStatus(t: ToDo): TodoStatusLabel {
  if (t.status === 'cancelled' || t.status === 'deleted' || t.reviewState === 'rejected') return 'Cancelled';
  if (t.status === 'handled' || t.reviewState === 'confirmed') return 'Completed';
  if (t.reviewState === 'completed') return 'To Confirm';
  if (t.dispatchedAt || t.dispatchedSessionId || t.dispatchedTabLabel || t.status === 'in_discussion') return 'In Progress';
  return 'Pending';
}

export const isDone = (t: ToDo): boolean => { const s = deriveStatus(t); return s === 'Completed' || s === 'Cancelled'; };

/** No work to start: closed, or waiting for the person's Confirm / Reopen (the backend refuses
 *  to hand over one in review). */
export const isSettled = (s: TodoStatusLabel): boolean => s === 'Completed' || s === 'Cancelled' || s === 'To Confirm';

/** Swarm Out holds it: handing it over again is refused until it is back to pending. */
export const withSwarmOut = (t: ToDo): boolean => t.dispatchedTabLabel === 'Swarm Out';

/** Whether it may go into a chat tab: open, and not with Swarm Out (a tab's record would
 *  replace Swarm Out's, and it could be handed over a second time while it is worked on). */
export const canDoInTab = (t: ToDo): boolean => !isSettled(deriveStatus(t)) && !withSwarmOut(t);

/** Why it waits for the person's confirmation (backend attention_authority._todo_wait): what it
 *  waited for has happened, what is left is theirs, or its date passed (confirming cancels it). */
export type TodoWait = 'done' | 'yours' | 'lapsed';
export function waitOf(t: ToDo): TodoWait {
  const wp = parseWorkPacket(t.linkedContext);
  return wp?.review_suggested_by === 'close_judge' ? 'yours' : wp?.review_suggested_then === 'expire' ? 'lapsed' : 'done';
}

/** The active list and the history as one: one row per id, the newer of two, none deleted. */
export function mergeRows(active: ToDo[], history: ToDo[]): ToDo[] {
  const byId = new Map<string, ToDo>();
  for (const t of [...active, ...history]) {
    if (t.status === 'deleted') continue;
    const prev = byId.get(t.id);
    if (!prev || (t.updatedAt ?? '') > (prev.updatedAt ?? '')) byId.set(t.id, t);
  }
  return [...byId.values()];
}

const pad = (n: number) => String(n).padStart(2, '0');
const dayOf = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

/** The day it is due, `YYYY-MM-DD`; '' when it has none. A bare date (what an agent writes) comes
 *  back from the backend as midnight UTC: it is that day anywhere. Any other time with a zone is
 *  the day it falls on where the person is. */
export function dueDay(t: Pick<ToDo, 'dueDate'>): string {
  const v = t.dueDate ?? '';
  if (!/^\d{4}-\d{2}-\d{2}/.test(v)) return '';
  if (!/T.*(Z|[+-]\d{2}:?\d{2})$/.test(v) || /T00:00:00(\.0+)?(Z|\+00:?00)$/.test(v)) return v.slice(0, 10);
  const at = new Date(v);
  return Number.isNaN(at.getTime()) ? '' : dayOf(at);
}

/** Due the whole of that day where the person is: overdue only once it is over. */
export const endOfDay = (day: string): string => {
  const [y, m, d] = day.split('-').map(Number);
  return new Date(y, m - 1, d, 23, 59, 59).toISOString();
};

const SOON_DAYS = 7;
/** After every day there is: what is not pressing has none to sort by. */
const LAST_DAY = '9999-12-31';
/** 'late': its day is over. 'soon': within a week. */
export function dueState(t: Pick<ToDo, 'dueDate'>, now: Date = new Date()): 'late' | 'soon' | 'later' | null {
  const day = dueDay(t);
  if (!day) return null;
  if (day < dayOf(now)) return 'late';
  return day <= dayOf(new Date(now.getFullYear(), now.getMonth(), now.getDate() + SOON_DAYS)) ? 'soon' : 'later';
}

/** What is still to do, as the list shows it: what somebody else works on last; before it what
 *  is late or due within a week by its day, then by priority, the newest first. */
export function orderOpen(rows: ToDo[], now: Date = new Date()): ToDo[] {
  const rank = (t: ToDo): [number, string, number] => {
    const due = dueState(t, now);
    const pressing = due === 'late' || due === 'soon';
    return [deriveStatus(t) === 'In Progress' ? 2 : pressing ? 0 : 1, pressing ? dueDay(t) : LAST_DAY, PRIORITY_RANK[t.priority]];
  };
  return rows.map((t) => ({ t, r: rank(t) })).sort((a, b) => a.r[0] - b.r[0] || a.r[1].localeCompare(b.r[1])
    || a.r[2] - b.r[2] || b.t.createdAt.localeCompare(a.t.createdAt)).map((x) => x.t);
}

/** The finished rows, the last one first; within `days` of `now`, null: all. When it was
 *  finished: its completedAt, else its last change. */
export function settledWithin(rows: ToDo[], days: number | null, now: Date = new Date()): ToDo[] {
  const at = (t: ToDo) => Date.parse(t.completedAt ?? t.updatedAt) || 0;
  const cutoff = days == null ? -Infinity : now.getTime() - days * 86_400_000;
  return rows.filter((t) => at(t) >= cutoff).sort((a, b) => at(b) - at(a));
}

/** `edits` into the stored work packet, every other key kept (a hand-over reads files, commits,
 *  documents, sessions, notes, … which the form does not show). An empty value removes its
 *  key; '' when nothing is left, which is sent and stored (undefined would not be). */
export function mergeWorkPacket(existing: string | null, edits: Partial<WorkPacket>): string {
  const merged: WorkPacket = { ...(parseWorkPacket(existing) ?? {}) };
  for (const [k, v] of Object.entries(edits)) {
    if (v === undefined || v === '' || (Array.isArray(v) && v.length === 0)) delete merged[k];
    else merged[k] = v;
  }
  return Object.keys(merged).length ? JSON.stringify(merged) : '';
}
