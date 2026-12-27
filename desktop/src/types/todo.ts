/**
 * Canonical Todo entity types.
 *
 * Single source of truth for the ToDo domain entity across the app (Radar
 * sidebar, Welcome screen). The shape mirrors the backend
 * `ToDoResponse` (backend/schemas/todo.py) exactly — status values are the
 * raw backend enum (snake_case, e.g. `in_discussion`), and response fields
 * that the backend may omit are `| null`.
 */

/** Lifecycle status of a ToDo — values match the backend ToDoStatus enum verbatim. */
export type ToDoStatus =
  | 'pending'
  | 'overdue'
  | 'in_discussion'
  | 'handled'
  | 'cancelled'
  | 'deleted';

/** Source type for a ToDo — values match the backend ToDoSourceType enum. */
export type ToDoSourceType =
  | 'manual'
  | 'email'
  | 'slack'
  | 'meeting'
  | 'integration'
  | 'chat'
  | 'ai_detected';

/** Priority level of a ToDo. */
export type Priority = 'high' | 'medium' | 'low' | 'none';

/**
 * A ToDo item as returned by the backend (GET /todos).
 *
 * Optional/omittable fields are `| null` (the API returns null, not absent).
 */
export interface ToDo {
  id: string;
  workspaceId: string;
  title: string;
  description: string | null;
  source: string | null;
  sourceType: ToDoSourceType;
  status: ToDoStatus;
  priority: Priority;
  dueDate: string | null;
  linkedContext: string | null;
  taskId: string | null;
  // ToDo flow-closure fields (run_5088b841, A2) — mirror A1's 7 backend columns.
  // review dimension is ORTHOGONAL to status (zones derived from both).
  reviewState: 'completed' | 'confirmed' | 'rejected' | null;
  reviewKind: 'manual' | 'auto' | null;
  dispatchedSessionId: string | null;
  dispatchedTabLabel: string | null;
  dispatchedAt: string | null;
  completedAt: string | null;
  reviewedAt: string | null;
  /** The external object the ToDo is about (normalized URL or `<kind>:<id>`). */
  sourceRef: string | null;
  /** What the ToDo waits for: a fact a machine checks (backend core/todo_conditions). */
  doneWhen: ToDoCondition | null;
  /** The evidence Swarm closed it on; null when it was not closed that way. */
  closedBy: ToDoClosedBy | null;
  /** The close judge's record when Swarm closed it on the judge's verdict
   *  (backend core/todo_close_judge): the evidence it closed on, when. */
  closedByJudge: ToDoJudgeClose | null;
  /** Who must act on it (backend core/todo_admission.effective_owner). */
  owner: ToDoOwner;
  createdAt: string;
  updatedAt: string;
}

/** A completion condition, as the backend stores it (core/todo_conditions.parse). */
export interface ToDoCondition {
  kind: string;
  ref?: string;
  states?: string[];
  at?: string;
  then: 'done' | 'expire';
}

/** What an automatic close recorded (core/todo_conditions.evidence_of). */
export interface ToDoClosedBy {
  by: 'swarm';
  condition: ToDoCondition;
  observed: string;
  source: string;
  then: 'done' | 'expire';
  checkedAt: string;
}

/** Who must act on a ToDo (backend schemas/todo.py ToDoOwner). */
export type ToDoOwner = 'person' | 'swarm';

/** Swarm closed it on the close judge's verdict (closed_by with by=close_judge). */
export interface ToDoJudgeClose {
  verdict: 'close';
  evidence: string[];
  judgeSession: string;
  at: string;
}

export interface ToDoCreateRequest {
  workspaceId?: string;
  title: string;
  description?: string;
  source?: string;
  sourceType?: ToDoSourceType;
  /** Required by the backend's admission: high, medium or low (never none). */
  priority?: Priority;
  /** Required by the backend's admission: who must act on it. */
  owner?: ToDoOwner;
  dueDate?: string;
  /** JSON-encoded work packet (next_step/files/design_docs/…). The manual
   *  New-ToDo form encodes `{ next_step }` here; backend ToDoCreate accepts it
   *  (schemas/todo.py). Without threading this, a form's next_step is a no-op
   *  (Gate-1 A3 C1). */
  linkedContext?: string;
}

export interface ToDoUpdateRequest {
  title?: string;
  description?: string;
  status?: ToDoStatus;
  priority?: Priority;
  /** null takes the date off */
  dueDate?: string | null;
  /** JSON-encoded work packet. REQUIRED for edit-save to persist a work-packet
   *  change (next_step, notes, …): without threading this, todo_manager.update()
   *  has nothing to write and PUT silently drops the edit (run_162b8817 — the
   *  same silent-no-op class as the create-side Gate-1 A3 bug). The edit path must
   *  read-merge the existing packet and send the FULL JSON here (never overwrite
   *  the fields the form doesn't expose: files/design_docs/commits/sessions/
   *  memory_refs/blockers/acceptance/notes). */
  linkedContext?: string;
}

/** A file attached to a ToDo. Metadata lives in the todo_attachments table; the
 *  file is on disk at <workspace>/relPath. (run_162b8817) */
export interface ToDoAttachment {
  id: string;
  todoId: string;
  filename: string;
  relPath: string;
  size: number;
  createdAt: string;
}
