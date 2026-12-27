/**
 * todoTable — pure derivation helpers for the ToDo flat-table workbench
 * (run_7ccfe39f). Replaces todoZones' 4-zone board derivation with a single
 * sortable table: status label, sort, range filter, KPI + 2 chart aggregations.
 *
 * ALL functions are pure + React-free so they unit-test independently. The React
 * surface (ToDoContent) is a thin renderer over these.
 *
 * Status derivation collapses (status, reviewState, dispatched_*) to 5 flat labels.
 * A terminal state wins over a dispatch signal (a dispatched-then-confirmed todo is
 * Completed, not In Progress). Precedence:
 *   Cancelled   status in (cancelled, deleted) OR reviewState=rejected
 *   Completed   status=handled OR reviewState=confirmed
 *   To Confirm  open (pending / overdue / in_discussion) with reviewState=completed:
 *               something other than the person said it is done (a model, a session,
 *               a met condition on the person's own ToDo); it waits for the person's
 *               Confirm or Reopen and is NOT done yet
 *   In Progress dispatched (session/tab/at) OR status=in_discussion
 *   Pending     everything else (pending / overdue)
 *
 * ⚠️ `reviewState='rejected'` is CANCELLED, not Completed. The backend reject flow
 * sets status=cancelled + reviewState=rejected AND spawns a fresh pending todo — the
 * rejected original was NOT completed (work was rejected), so among the 4 labels it is
 * Cancelled. Lumping it into Completed (green) mislabels a rejected item as done — a
 * real case because history() surfaces rejected terminal todos into the table.
 */
import type { ToDo, ToDoSourceType } from '../../types/todo';

export type TodoStatusLabel = 'Pending' | 'In Progress' | 'To Confirm' | 'Completed' | 'Cancelled';

/** The 7 sortable table columns. */
export type SortKey = 'priority' | 'title' | 'source' | 'status' | 'created' | 'updated' | 'completed';
export type SortDir = 'asc' | 'desc';

/** Priority ordering for sort + tiebreaker (lower = higher priority). */
export const PRIORITY_RANK: Record<ToDo['priority'], number> = {
  high: 0,
  medium: 1,
  low: 2,
  none: 3,
};

/** The name shown for each source. Exhaustive: a value added to ToDoSourceType without a
 *  name here fails the typecheck. Sorting and counting keep using the raw value. */
const SOURCE_LABEL_KEY: Record<ToDoSourceType, string> = {
  manual: 'ui.ToDoOverlay.source_manual',
  email: 'ui.ToDoOverlay.source_email',
  slack: 'ui.ToDoOverlay.source_slack',
  meeting: 'ui.ToDoOverlay.source_meeting',
  integration: 'ui.ToDoOverlay.source_integration',
  chat: 'ui.ToDoOverlay.source_chat',
  ai_detected: 'ui.ToDoOverlay.source_ai_detected',
};

/** The translated name of a source. A value this build does not know (a newer backend)
 *  shows as it is. */
export function sourceLabel(t: (key: string) => string, source: ToDoSourceType): string {
  const key = SOURCE_LABEL_KEY[source];
  return key ? t(key) : source;
}

const STATUS_RANK: Record<TodoStatusLabel, number> = {
  Pending: 0,
  'In Progress': 1,
  'To Confirm': 2,
  Completed: 3,
  Cancelled: 4,
};

/** Derive the flat table status label from the raw ToDo (precedence-ordered). */
export function deriveStatus(t: ToDo): TodoStatusLabel {
  // Cancelled is terminal-not-done: an explicit cancel/delete OR a REJECTED review
  // (backend reject sets status=cancelled + reviewState=rejected). Checked BEFORE the
  // Completed branch so a rejected item never renders as green "Completed" (Gate-2 HIGH).
  if (t.status === 'cancelled' || t.status === 'deleted' || t.reviewState === 'rejected') {
    return 'Cancelled';
  }
  if (t.status === 'handled' || t.reviewState === 'confirmed') {
    return 'Completed';
  }
  if (t.reviewState === 'completed') {
    // only a suggestion: open work until the person confirms it (or reopens it)
    return 'To Confirm';
  }
  if (t.dispatchedAt || t.dispatchedSessionId || t.dispatchedTabLabel || t.status === 'in_discussion') {
    return 'In Progress';
  }
  return 'Pending';
}

/** A label with no work to start: closed, or waiting for the person's Confirm / Reopen
 *  (the backend refuses a hand-off of a ToDo in review). */
export function isSettled(status: TodoStatusLabel): boolean {
  return status === 'Completed' || status === 'Cancelled' || status === 'To Confirm';
}

/** Whether the person may still take a ToDo into a chat tab themselves: it is open, not
 *  waiting for their confirmation, and not already with Swarm Out. Once Swarm Out holds it (the hand-off records
 *  dispatchedTabLabel = "Swarm Out"), a tab dispatch would overwrite that record, and the
 *  ToDo could then be handed to Swarm Out a second time while it is still working on it;
 *  retreat it first. */
export function canDoInTab(t: ToDo): boolean {
  return !isSettled(deriveStatus(t)) && t.dispatchedTabLabel !== 'Swarm Out';
}

/** Primary comparator value for a sort key (higher = later in a `desc` sort). */
function primaryValue(t: ToDo, key: SortKey): number | string {
  switch (key) {
    case 'priority': return PRIORITY_RANK[t.priority];
    case 'title':    return t.title.toLocaleLowerCase();
    case 'source':   return t.sourceType;
    case 'status':   return STATUS_RANK[deriveStatus(t)];
    case 'created':  return t.createdAt;
    case 'updated':  return t.updatedAt;
    case 'completed': return t.completedAt ?? ''; // null → '' sorts last in desc
  }
}

/**
 * Stable sort (pure — returns a new array). Ties on the primary key break by
 * PRIORITY_RANK then createdAt-desc so equal-primary rows have a deterministic
 * order (the default view = newest-first with high-priority above on same date).
 */
export function sortTodos(rows: ToDo[], key: SortKey, dir: SortDir): ToDo[] {
  const mul = dir === 'asc' ? 1 : -1;
  return [...rows].sort((a, b) => {
    const av = primaryValue(a, key);
    const bv = primaryValue(b, key);
    let cmp: number;
    if (typeof av === 'number' && typeof bv === 'number') cmp = av - bv;
    else cmp = String(av).localeCompare(String(bv));
    if (cmp !== 0) return cmp * mul;
    // tiebreakers (direction-independent so equal-primary order is stable):
    const pr = PRIORITY_RANK[a.priority] - PRIORITY_RANK[b.priority];
    if (pr !== 0) return pr;
    return b.createdAt.localeCompare(a.createdAt); // newest first on full tie
  });
}

/** The settled rows that were settled within `days` of `now` (inclusive); null = all.
 *  When a row was settled: its completedAt, else its last change. */
export function settledWithin(rows: ToDo[], days: number | null, now: Date = new Date()): ToDo[] {
  if (days == null) return rows;
  const cutoff = now.getTime() - days * 86_400_000;
  return rows.filter((t) => (Date.parse(t.completedAt ?? t.updatedAt) || 0) >= cutoff);
}
