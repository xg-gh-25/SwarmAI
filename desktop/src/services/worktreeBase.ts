/**
 * Worktree base service — where run and session worktrees live (backend
 * core/worktree_base.py): GET /settings/worktree-base reads what is in effect and why a
 * new base has not taken effect yet; the base itself is the `worktree_base` setting,
 * saved through PUT /settings.
 *
 * Key exports: ``WorktreeBaseStatus``, ``worktreeBaseService`` (``status``, ``save``).
 */
import api from './api';

export interface WorktreeBaseStatus {
  /** the base the setting names (`~/SwarmAI` by default) */
  configured: string;
  /** the base in effect (the app data folder until the switch) */
  effective: string;
  runRoot: string;
  sessionRoot: string;
  /** the configured base is the one in effect */
  active: boolean;
  /** why the configured base cannot be used, or null */
  problem: string | null;
  /** worktrees that still keep the old roots in use */
  pending: string[];
}

export const worktreeBaseService = {
  async status(): Promise<WorktreeBaseStatus> {
    const d = (await api.get<Record<string, unknown>>('/settings/worktree-base')).data;
    return {
      configured: String(d.configured ?? ''),
      effective: String(d.effective ?? ''),
      runRoot: String(d.run_root ?? ''),
      sessionRoot: String(d.session_root ?? ''),
      active: d.active === true,
      problem: typeof d.problem === 'string' ? d.problem : null,
      pending: Array.isArray(d.pending) ? d.pending.map(String) : [],
    };
  },

  /** Save the base; an empty value resets the default. Rejects with the backend's reason. */
  async save(base: string): Promise<void> {
    await api.put('/settings', { worktree_base: base });
  },
};
