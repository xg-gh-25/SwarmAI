/** How a scheduled job is doing: failing (its last run failed or could not sign in, which is
 *  not counted in consecutiveFailures), idle (off, or never run), healthy. The same rule as the
 *  backend's failing count (routers/jobs status). */
import type { JobRosterRow } from '../../services/jobs';

export type JobHealth = 'failing' | 'healthy' | 'idle';

export function jobHealth(j: JobRosterRow): JobHealth {
  if (!j.enabled) return 'idle';
  if (j.consecutiveFailures > 0 || j.lastStatus === 'failed' || j.lastStatus === 'auth_failed') return 'failing';
  return j.lastStatus === 'never' ? 'idle' : 'healthy';
}
