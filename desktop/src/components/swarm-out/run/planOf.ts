/**
 * The piece of work a run belongs to, as its page names it: the task's title, the
 * run's number in the plan's own order (it stays when runs are added), the runs of the task
 * in that order, and every attempt at this one. Null for a run sent on its own. Pure.
 *
 * @exports runTask, RunTask
 */
import type { DispatchPlanAttempt, DispatchPlanView, SwarmOutRun } from '../../../services/swarmOut';
import { groupKey } from '../runGroups';

export interface RunTask {
  title: string;
  /** the plan's id of this piece: never shown, taken off the run's title */
  wp: string;
  n: number;
  total: number;
  /** the listed runs of the task, in the plan's order */
  order: string[];
  attempts: DispatchPlanAttempt[];
}

export function runTask(r: SwarmOutRun, runs: SwarmOutRun[], plans: DispatchPlanView[] | null): RunTask | null {
  const key = groupKey(r);
  const plan = key ? plans?.find((p) => `${p.kind === 'run' ? 'run' : 'plan'}:${p.plan}` === key) : undefined;
  if (!plan) return null;
  const sent = (p: DispatchPlanView['packages'][number]) => p.dispatch_id === r.dispatch_id || !!p.attempts?.some((a) => a.dispatch_id === r.dispatch_id);
  const at = plan.packages.findIndex(sent);
  if (at < 0) return null;
  const listed = new Set(runs.map((x) => x.dispatch_id));
  // an earlier attempt that is looked at stands in its run's place
  const order = plan.packages.map((p, i) => (i === at ? r.dispatch_id : p.dispatch_id)).filter((x): x is string => !!x && listed.has(x));
  return { title: plan.title, wp: plan.packages[at].wp, n: at + 1, total: plan.packages.length, order, attempts: plan.packages[at].attempts ?? [] };
}
