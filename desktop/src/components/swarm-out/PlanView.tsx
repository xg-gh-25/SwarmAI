/**
 * Reading dispatch plans (GET /swarm-out/plans) and wording their durations. What draws them
 * is ./list (a task's runs as one numbered list).
 *
 * Exports: usePlans, usePlansRead, planDuration, placesOf
 */
import { useCallback, useEffect, useState } from 'react';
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

type PlansQuery = { session?: string | null; run?: string | null; scope?: 'all' | null };

/** The plans of a session, of a lead run, or every plan of this person (``scope: 'all'``,
 *  the Swarm Out panel), read again every PLANS_POLL_MS while ``poll`` holds; null until
 *  the first answer. A lead run whose plan could not be read has none (``[]``), so its card
 *  can list the run's children without it. */
export function usePlans(q: PlansQuery, poll = true): DispatchPlanView[] | null {
  return usePlansRead(q, poll).plans;
}

/** The same, with whether the last read failed (the plans stay as last read) and a way to ask again. */
export function usePlansRead(q: PlansQuery, poll = true): { plans: DispatchPlanView[] | null; failed: boolean; reload: () => void } {
  const [plans, setPlans] = useState<DispatchPlanView[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [asked, setAsked] = useState(0);
  const key = q.session ? `s:${q.session}` : q.run ? `r:${q.run}` : q.scope === 'all' ? 'all' : '';
  useEffect(() => {
    if (!key) { setPlans(null); return undefined; }
    let gone = false;
    const query = q.session ? { session: q.session } : q.run ? { run: q.run } : { scope: 'all' as const };
    // a failure of any kind (an older daemon without the route too) leaves the plan as last read
    const load = () => Promise.resolve().then(() => swarmOutService.plans(query))
      .then((p) => { if (!gone) { setPlans(p); setFailed(false); } })
      .catch(() => { if (!gone) { setFailed(true); if (q.run) setPlans((p) => p ?? []); } });
    load();
    if (!poll) return () => { gone = true; };
    const timer = window.setInterval(load, PLANS_POLL_MS);
    return () => { gone = true; window.clearInterval(timer); };
    // the query is the key
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, poll, asked]);
  const reload = useCallback(() => setAsked((n) => n + 1), []);
  return { plans, failed, reload };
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
