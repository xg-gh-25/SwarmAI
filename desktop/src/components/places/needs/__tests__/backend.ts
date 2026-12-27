/** The backend as the Needs You tests meet it: one answer per route, in the shapes its models
 *  return (backend/core/attention_authority AttentionItem.to_dict, schemas/todo ToDoResponse,
 *  core/bots/roster). No app code is imported here, so it can stand in for services/api. */
import { vi } from 'vitest';

type Answer = unknown | ((config?: unknown, body?: unknown) => unknown);
/** `GET /attention` and so on → its body, or a function of the call (which may throw). */
export const routes: Record<string, Answer> = {};
export const calls: Array<{ method: string; url: string; body?: unknown }> = [];

const answer = (method: string) => async (url: string, a?: unknown, b?: unknown) => {
  const body = method === 'GET' || method === 'DELETE' ? undefined : a;
  calls.push({ method, url, body });
  const key = `${method} ${url.split('?')[0]}`;
  if (!(key in routes)) throw new Error(`no answer for ${key}`);
  const r = routes[key];
  return { data: typeof r === 'function' ? await (r as (c?: unknown, b?: unknown) => unknown)(b ?? a, body) : r, status: 200, headers: {} };
};
export const http = { get: vi.fn(answer('GET')), post: vi.fn(answer('POST')), put: vi.fn(answer('PUT')), delete: vi.fn(answer('DELETE')) };
export const sent = (method: string, url: string) => calls.filter((c) => c.method === method && c.url.split('?')[0] === url);

export const item = (id: string, source: string, context: Record<string, unknown>, over: Record<string, unknown> = {}) => ({
  id, source, tier: 'review', brain: null, title: `title of ${id}`, summary: `summary of ${id}`, detail: '', handler: 'person', since: null, auto: null,
  dispatch: { message: `prompt of ${id}`, context }, ...over,
});
export type Item = ReturnType<typeof item>;
export const queue = (...items: Item[]) => {
  const n = (f: (i: Item) => boolean) => items.filter(f).length;
  return { items, counts: { blocking: n((i) => i.tier === 'blocking'), review: n((i) => i.tier === 'review'), person: n((i) => i.handler === 'person'), agent: n((i) => i.handler === 'agent') } };
};
/** The queue as the backend would answer after each decision: one answer per read, the last one kept. */
export const answers = (...all: unknown[]) => { let n = 0; return () => { const a = all[Math.min(n, all.length - 1)]; n += 1; if (a instanceof Error) throw a; return a; }; };

export const todo = (id: string, over: Record<string, unknown> = {}) => ({
  id, workspace_id: 'swarmws', title: `todo ${id}`, description: null, source: null, source_type: 'manual', status: 'pending', priority: 'medium', due_date: null,
  linked_context: null, task_id: null, review_state: null, review_kind: null, dispatched_session_id: null, dispatched_tab_label: null, dispatched_at: null,
  completed_at: null, reviewed_at: null, source_ref: null, done_when: null, closed_by: null, owner: 'person', created_at: '2026-12-20T08:00:00+00:00', updated_at: '2026-12-20T08:00:00+00:00', ...over,
});
export const waiting = (id: string, wait: 'done' | 'yours' | 'lapsed' = 'done') => item(`todo:confirm_${id}`, 'todo', { kind: 'todo_confirm', todo_id: id, name: `todo ${id}`, wait },
  { title: `Is this done? todo ${id}`, summary: 'Swarm says this is done.', detail: 'Swarm says this is done.' });

