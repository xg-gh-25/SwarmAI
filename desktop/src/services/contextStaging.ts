/**
 * Staged context-file changes (backend routers/context_staging.py, core/context_staging.py).
 *
 * An agent's write to a file read into every prompt (TOOLS, USER, STEERING ...) is staged
 * instead of written. The person decides each one: `adopt` applies it, `discard` drops it.
 * Both POSTs are the person's (the backend checks the caller; the api client sends the
 * person's caller key on every write, services/callerKey.ts), so they are called only from
 * a button the person clicks, never on an agent's behalf.
 *
 * The staged text is untrusted (it may be an injected instruction): it is shown as plain
 * text only, never rendered as markdown or sent to a chat as a prompt.
 *
 * @exports contextStagingService, StagedChange
 */
import api from './api';

export interface StagedChange {
  id: string;
  status: string;
  /** the file it changes (TOOLS.md ...) */
  name: string;
  /** `context`: the file in a `.context` folder; `template`: the product's own copy of it */
  location?: string;
  /** where it is on this machine */
  path?: string;
  /** false: the file moved on since it was staged in a way that cannot be applied */
  adoptable: boolean;
  why_not_adoptable: string | null;
  staged_at: string | null;
  /** the last adopt that failed, and why */
  last_error: string | null;
  /** what it changes, a unified diff as plain text */
  diff: string;
}

export const contextStagingService = {
  async list(): Promise<StagedChange[]> {
    const r = await api.get<{ items: StagedChange[] }>('/context-staging');
    return r.data.items ?? [];
  },
  async adopt(id: string): Promise<void> {
    await api.post(`/context-staging/${encodeURIComponent(id)}/adopt`);
  },
  async discard(id: string): Promise<void> {
    await api.post(`/context-staging/${encodeURIComponent(id)}/discard`);
  },
};
