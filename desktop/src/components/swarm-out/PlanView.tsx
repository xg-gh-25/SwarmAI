/**
 * Reading dispatch plans (GET /swarm-out/plans) and wording their durations. What draws them
 * is ./list (a task's runs as one numbered list).
 *
 * Exports: usePlans, planDuration, placesOf
 */
import { useEffect, useState } from 'react';
import { swarmOutService, type DispatchPlanAttempt, type DispatchPlanView } from '../../services/swarmOut';
import { PLANS_POLL_MS } from './runsPoll';

/** "35m", "1h12m", "2d3h" (the backend's text DAG says the same: core/dispatch_plan.duration). */
export function planDuration(seconds: number | null | undefined): string {
  if (seconds == null) return '—';
  const m = Math.floor(seconds / 60);
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  const mm = m % 60;
  if (h < 48) return mm ? `${h}h${String(mm).padStart(2, '0')}m` : `${h}h`;
  return `${Math.floor(h / 24)}d${h % 24}h`;
}

/** The plans of a session, of a lead run, or every plan of this person (``scope: 'all'``,
 *  the Swarm Out panel), read again every PLANS_POLL_MS while ``poll`` holds; null until
 *  the first answer. A lead run whose plan could not be read has none (``[]``), so its card
 *  can list the run's children without it. */
export function usePlans(q: { session?: string | null; run?: string | null; scope?: 'all' | null }, poll = true): DispatchPlanView[] | null {
  const [plans, setPlans] = useState<DispatchPlanView[] | null>(null);
  const key = q.session ? `s:${q.session}` : q.run ? `r:${q.run}` : q.scope === 'all' ? 'all' : '';
  useEffect(() => {
    if (!key) { setPlans(null); return undefined; }
    let gone = false;
    const query = q.session ? { session: q.session } : q.run ? { run: q.run } : { scope: 'all' as const };
    // a failure of any kind (an older daemon without the route too) leaves the plan as last read
    const load = () => Promise.resolve().then(() => swarmOutService.plans(query))
      .then((p) => { if (!gone) setPlans(p); })
      .catch(() => { if (!gone && q.run) setPlans((p) => p ?? []); });
    load();
    if (!poll) return () => { gone = true; };
    const timer = window.setInterval(load, PLANS_POLL_MS);
    return () => { gone = true; window.clearInterval(timer); };
    // the query is the key
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, poll]);
  return plans;
}

/** What the pop-up says of each of the plan's runs: where it is, and every try of it. */
export function placesOf(plan: DispatchPlanView) {
  const places = new Map<string, { plan: string; wp: string }>();
  const attempts = new Map<string, DispatchPlanAttempt[]>();
  for (const p of plan.packages) {
    for (const a of p.attempts ?? []) {
      places.set(a.dispatch_id, { plan: plan.title, wp: p.wp });
      attempts.set(a.dispatch_id, p.attempts ?? []);
    }
    if (p.dispatch_id) places.set(p.dispatch_id, { plan: plan.title, wp: p.wp });
  }
  return { places, attempts };
}
