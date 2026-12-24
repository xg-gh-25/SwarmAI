/**
 * ToDos service for managing Signals/ToDo entities.
 */
import api from './api';
import type {
  ToDo,
  ToDoCreateRequest,
  ToDoUpdateRequest,
  ToDoStatus,
  ToDoAttachment,
  ToDoCondition,
  ToDoClosedBy,
  ToDoJudgeClose,
} from '../types/todo';

/** A stored JSON object column: an object, or its JSON text (an archived row keeps the
 *  raw text), else null. */
function storedObject(value: unknown): Record<string, unknown> | null {
  if (value && typeof value === 'object' && !Array.isArray(value)) return value as Record<string, unknown>;
  if (typeof value === 'string' && value.trim()) {
    try {
      const parsed = JSON.parse(value);
      return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : null;
    } catch {
      return null;
    }
  }
  return null;
}

function toCondition(value: unknown): ToDoCondition | null {
  const c = storedObject(value);
  if (!c || typeof c.kind !== 'string') return null;
  return {
    kind: c.kind,
    ref: typeof c.ref === 'string' ? c.ref : undefined,
    states: Array.isArray(c.states) ? c.states.filter((x): x is string => typeof x === 'string') : undefined,
    at: typeof c.at === 'string' ? c.at : undefined,
    then: c.then === 'expire' ? 'expire' : 'done',
  };
}

function toClosedBy(value: unknown): ToDoClosedBy | null {
  const e = storedObject(value);
  const condition = toCondition(e?.condition);
  if (!e || !condition) return null;
  return {
    by: 'swarm',
    condition,
    observed: String(e.observed ?? ''),
    source: String(e.source ?? ''),
    then: e.then === 'expire' ? 'expire' : 'done',
    checkedAt: String(e.checked_at ?? ''),
  };
}

function toJudgeClose(value: unknown): ToDoJudgeClose | null {
  const e = storedObject(value);
  if (!e || e.by !== 'close_judge' || e.verdict !== 'close') return null;
  return {
    verdict: 'close',
    evidence: Array.isArray(e.evidence) ? e.evidence.map((x) => String(x)) : [],
    judgeSession: String(e.judge_session ?? ''),
    at: String(e.at ?? ''),
  };
}

/** Convert snake_case API response to camelCase frontend type. */
export function toCamelCase(data: Record<string, unknown>): ToDo {
  return {
    id: data.id as string,
    workspaceId: data.workspace_id as string,
    title: data.title as string,
    description: (data.description as string) ?? null,
    source: (data.source as string) ?? null,
    sourceType: data.source_type as ToDo['sourceType'],
    status: data.status as ToDo['status'],
    priority: data.priority as ToDo['priority'],
    dueDate: (data.due_date as string) ?? null,
    linkedContext: (data.linked_context as string) ?? null,
    taskId: (data.task_id as string) ?? null,
    // Flow-closure fields (A2) — thread all 7 or the overlay's zone derivation
    // silently sees undefined (the A1 _dict_to_response lesson, frontend side).
    reviewState: (data.review_state as ToDo['reviewState']) ?? null,
    reviewKind: (data.review_kind as ToDo['reviewKind']) ?? null,
    dispatchedSessionId: (data.dispatched_session_id as string) ?? null,
    dispatchedTabLabel: (data.dispatched_tab_label as string) ?? null,
    dispatchedAt: (data.dispatched_at as string) ?? null,
    completedAt: (data.completed_at as string) ?? null,
    reviewedAt: (data.reviewed_at as string) ?? null,
    sourceRef: (data.source_ref as string) ?? null,
    doneWhen: toCondition(data.done_when),
    closedBy: toClosedBy(data.closed_by),
    closedByJudge: toJudgeClose(data.closed_by),
    owner: data.owner === 'swarm' ? 'swarm' : 'person',
    createdAt: data.created_at as string,
    updatedAt: data.updated_at as string,
  };
}

/** Convert camelCase frontend request to snake_case for API. */
export function toSnakeCase(
  data: ToDoCreateRequest | ToDoUpdateRequest
): Record<string, unknown> {
  const result: Record<string, unknown> = {};
  if ('workspaceId' in data && data.workspaceId !== undefined) result.workspace_id = data.workspaceId;
  if (data.title !== undefined) result.title = data.title;
  if (data.description !== undefined) result.description = data.description;
  if ('source' in data && data.source !== undefined) result.source = data.source;
  if ('sourceType' in data && data.sourceType !== undefined) result.source_type = data.sourceType;
  if ('status' in data && data.status !== undefined) result.status = data.status;
  if (data.priority !== undefined) result.priority = data.priority;
  if ('owner' in data && data.owner !== undefined) result.owner = data.owner;
  if ('dueDate' in data && data.dueDate !== undefined) result.due_date = data.dueDate;
  if ('linkedContext' in data && data.linkedContext !== undefined) result.linked_context = data.linkedContext;
  return result;
}

export const todosService = {
  /** List ToDos with optional filters. */
  async list(
    workspaceId?: string,
    status?: ToDoStatus,
    limit?: number,
    offset?: number
  ): Promise<ToDo[]> {
    const params = new URLSearchParams();
    if (workspaceId) params.append('workspace_id', workspaceId);
    if (status) params.append('status', status);
    if (limit !== undefined) params.append('limit', String(limit));
    if (offset !== undefined) params.append('offset', String(offset));

    const queryString = params.toString();
    const url = queryString ? `/todos?${queryString}` : '/todos';
    const response = await api.get(url);
    return response.data.map(toCamelCase);
  },

  /** Create a new ToDo. */
  async create(data: ToDoCreateRequest): Promise<ToDo> {
    const response = await api.post('/todos', toSnakeCase(data));
    return toCamelCase(response.data);
  },

  /** Update an existing ToDo. */
  async update(id: string, data: ToDoUpdateRequest): Promise<ToDo> {
    const response = await api.put(`/todos/${id}`, toSnakeCase(data));
    return toCamelCase(response.data);
  },

  /** Soft-delete a ToDo (sets status to deleted). */
  async delete(id: string): Promise<void> {
    await api.delete(`/todos/${id}`);
  },

  /** Mark a ToDo as handled (completed). */
  async markHandled(id: string): Promise<void> {
    await api.post(`/todos/${id}/mark-handled`);
  },

  /** The person confirms a ToDo waiting for them (To Confirm): it closes as done. */
  async confirm(id: string): Promise<ToDo> {
    const response = await api.post(`/todos/${id}/confirm`);
    return toCamelCase(response.data);
  },

  /** The person reopens a ToDo waiting for them, or a closed one: it is open work again
   *  (a closed one loses its completion condition, so the same fact does not close it). */
  async reopen(id: string): Promise<ToDo> {
    const response = await api.post(`/todos/${id}/reopen`);
    return toCamelCase(response.data);
  },

  /** Mark a ToDo as cancelled (dismissed). */
  async markCancelled(id: string): Promise<void> {
    await api.post(`/todos/${id}/mark-cancelled`);
  },

  /** Bind a ToDo to a chat session (drag-to-chat). */
  async bindToSession(sessionId: string, todoId: string): Promise<void> {
    await api.post(`/todos/bind-session/${sessionId}`, { todo_id: todoId });
  },

  // ── Attachments (run_162b8817) — files on disk, metadata in todo_attachments ──

  /** List a ToDo's attachments (metadata), newest first. */
  async listAttachments(todoId: string): Promise<ToDoAttachment[]> {
    const res = await api.get(`/todos/${todoId}/attachments`);
    return (res.data.attachments ?? []).map((d: Record<string, unknown>): ToDoAttachment => ({
      id: d.id as string,
      todoId: d.todo_id as string,
      filename: d.filename as string,
      relPath: d.rel_path as string,
      size: (d.size as number) ?? 0,
      createdAt: d.created_at as string,
    }));
  },

  /** Upload a file to a ToDo (multipart). Returns the created attachment row. */
  async uploadAttachment(todoId: string, file: File): Promise<ToDoAttachment> {
    const form = new FormData();
    form.append('file', file, file.name);
    // Do NOT set Content-Type — Axios sets multipart boundary automatically
    // (explicit Content-Type breaks the boundary). Same contract as chat transcribe.
    const res = await api.post(`/todos/${todoId}/attachments`, form, { timeout: 120_000 });
    const d = res.data as Record<string, unknown>;
    return {
      id: d.id as string,
      todoId: d.todo_id as string,
      filename: d.filename as string,
      relPath: d.rel_path as string,
      size: (d.size as number) ?? 0,
      createdAt: d.created_at as string,
    };
  },

  /** Delete one attachment (removes disk file + metadata row). */
  async deleteAttachment(todoId: string, attachmentId: string): Promise<void> {
    await api.delete(`/todos/${todoId}/attachments/${attachmentId}`);
  },

  // ── ToDo flow-closure (A2) ──────────────────────────────────────────

  /** Dispatch ①→②: record the dead snapshot (tab_label + timestamp now;
   *  session_id backfilled later at the tab's first send). Keeps status=pending. */
  async dispatch(id: string, tabLabel: string, sessionId?: string): Promise<ToDo> {
    const body: Record<string, unknown> = { tab_label: tabLabel };
    if (sessionId) body.session_id = sessionId;
    const response = await api.post(`/todos/${id}/dispatch`, body);
    return toCamelCase(response.data);
  },

  /** Dispatch ①→② through the conductor (backend core/todo_handoff): the packet goes
   *  into the Swarm Out session as one message, sent now or queued behind its running
   *  turn (`queued`). Rejects when the session did not take it; nothing is recorded then. */
  async handOff(id: string, sessionId: string, packet: string): Promise<{ queued: boolean }> {
    const response = await api.post(`/todos/${id}/hand-off`, { session_id: sessionId, packet });
    return { queued: response.data?.queued === true };
  },

  /** ↩ Retreat ②→①: clear the dispatch snapshot (dispatched but never progressed). */
  async retreat(id: string): Promise<ToDo> {
    const response = await api.post(`/todos/${id}/retreat`);
    return toCamelCase(response.data);
  },

  /** History rows (DB recent + archive), most-recent-first, absolute timestamps. */
  async history(limit?: number, windowDays?: number): Promise<{ todos: ToDo[]; count: number }> {
    const params = new URLSearchParams();
    if (limit !== undefined) params.append('limit', String(limit));
    if (windowDays !== undefined) params.append('window_days', String(windowDays));
    const qs = params.toString();
    const response = await api.get(qs ? `/todos/history?${qs}` : '/todos/history');
    return { todos: (response.data.todos ?? []).map(toCamelCase), count: response.data.count ?? 0 };
  },
};
