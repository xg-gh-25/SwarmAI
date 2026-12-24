/**
 * PlanView — one dispatch plan, as a conductor's work graph (design
 * docs/design/2026-11-30-session-dispatch-plan.md §4.6; mock
 * docs/design/2026-11-30-session-dispatch-plan-mock.html).
 *
 * A Swarm Run card's plan (its lead run's, SwarmRunCard). The run boards draw a plan as a
 * group of its runs instead (RunGroup, design docs/design/2026-11-30-runs-grouped-by-plan.md
 * §4.3), with the same graph (PlanGraph) when a group is folded; a chat's plan card
 * (PlanCard) draws it too. It answers two questions only: is the work moving, and is
 * anything mine to do? So:
 *  - a head line: the plan's name · N packages · how long its longest chain has taken;
 *  - one line that stands out (``planVerdict``): a package that waits on the person, in
 *    the amber of runReview.waitsOnPerson (only the person's waits count; a wait on the
 *    agent or the Hive never turns it amber), else the next step ("Ready to dispatch: W7",
 *    "Next: W8 waits for W6"; a package behind discarded ones is ended, never the next
 *    step), else that every package is done, or ended with how many were discarded;
 *  - the plan's DAG (PlanGraph, design docs/design/2026-11-30-plan-dag-in-chat.md §4.4):
 *    each package a node in its layer's row, each ``after`` an edge, so a child's
 *    dependencies stay on the Swarm Run card after it is dispatched. "Sent before its
 *    upstream" and "upstream closed later" are one small muted mark, explained on hover.
 * A click on a package that went out opens its big card (the caller's RunOverlay); on one
 * not sent it shows that package's task and acceptance. The graph, states and marks are
 * the backend's (GET /swarm-out/plans): nothing is computed here but which line stands
 * out (``planVerdict``).
 */
import { Suspense, lazy, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { swarmOutService, type DispatchPlanPackage, type DispatchPlanView, type SwarmOutRun } from '../../services/swarmOut';
import { waitsOnPerson } from './runReview';
import { PLANS_POLL_MS } from './runsPoll';
import { droppedWord } from './stage';
import { ErrorBoundary } from '../common/ErrorBoundary';
import { TONE_VAR } from './tone';

const muted = 'text-[var(--color-text-muted)]';
const dim = 'text-[var(--color-text-dim)]';
export { PLANS_POLL_MS };
// loaded with the first plan drawn: this module is in the app's main chunk (the run board
// reads planDuration), the drawing is not; one that fails to load leaves the plan's head
// and verdict standing (its own boundary)
const PlanGraph = lazy(() => import('./PlanGraph').then((m) => ({ default: m.PlanGraph })));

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
 *  the first answer. */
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
      .catch(() => { /* the plan stays as last read; the runs below still show */ });
    load();
    if (!poll) return () => { gone = true; };
    const timer = window.setInterval(load, PLANS_POLL_MS);
    return () => { gone = true; window.clearInterval(timer); };
    // the query is the key
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, poll]);
  return plans;
}

/** Whether a package that went out waits on the person now: its run's row, by today's
 *  rule (runReview.waitsOnPerson). */
export function packageWaitsOnPerson(p: DispatchPlanPackage, rows: Map<string, SwarmOutRun>): boolean {
  if (p.state !== 'sent' || !p.dispatch_id) return false;
  const r = rows.get(p.dispatch_id);
  return !!r && waitsOnPerson(r);
}

export type PlanVerdict =
  | { kind: 'you'; wps: string[] }
  /** every package accepted or dropped; ``dropped``: how many were discarded */
  | { kind: 'done'; dropped: number }
  | { kind: 'ready'; wps: string[] }
  | { kind: 'next'; wp: string; wps: string[] }
  | { kind: 'closed'; wp: string; wps: string[] }
  /** every package still to end is out; *dropped*: those that never will go out */
  | { kind: 'sent'; dropped: string[] };

/** The one line that stands out (see the header). */
export function planVerdict(plan: DispatchPlanView, rows: Map<string, SwarmOutRun>): PlanVerdict {
  const you = plan.packages.filter((p) => packageWaitsOnPerson(p, rows)).map((p) => p.wp);
  if (you.length) return { kind: 'you', wps: you };
  if (plan.done) return { kind: 'done', dropped: plan.packages.filter((p) => p.dropped).length };
  if (plan.ready.length) return { kind: 'ready', wps: plan.ready };
  const waiting = plan.packages.find((p) => p.state === 'waiting');
  if (waiting) return { kind: 'next', wp: waiting.wp, wps: waiting.waits_for ?? [] };
  // a package dropped behind discarded ones has ended: not a closed upstream to decide on
  const shut = plan.packages.find((p) => p.state === 'upstream_closed' && !p.dropped);
  if (shut) return { kind: 'closed', wp: shut.wp, wps: shut.closed_upstream ?? [] };
  return { kind: 'sent', dropped: plan.packages.filter((p) => !p.sent && p.dropped).map((p) => p.wp) };
}

export function PlanView({ plan, runs, onOpenRun, title }: {
  plan: DispatchPlanView;
  /** the runs answer's rows (the shared poll): whose waits are the person's */
  runs: SwarmOutRun[];
  /** open the big card of a package's latest dispatch */
  onOpenRun: (dispatchId: string) => void;
  /** the head's name instead of the plan's (a Swarm Run card says "Plan") */
  title?: string;
}) {
  const { t } = useTranslation();
  const [shown, setShown] = useState<string | null>(null);
  const rows = new Map(runs.map((r) => [r.dispatch_id, r]));
  const by = new Map(plan.packages.map((p) => [p.wp, p]));
  const v = planVerdict(plan, rows);
  const verdict = v.kind === 'you' ? t('swarmOut.plan.waitsYou', { wp: v.wps.join(', ') })
    : v.kind === 'done' ? (v.dropped ? t('swarmOut.plan.allEnded', { count: plan.packages.length, dropped: v.dropped })
      : t('swarmOut.plan.allDone', { count: plan.packages.length }))
      : v.kind === 'ready' ? t('swarmOut.plan.ready', { wps: v.wps.join(', ') })
        : v.kind === 'next' ? t('swarmOut.plan.next', { wp: v.wp, wps: v.wps.join(', ') })
          : v.kind === 'closed' ? t('swarmOut.plan.closedNext', { wp: v.wp, wps: v.wps.join(', ') })
            : v.dropped.length ? t('swarmOut.plan.allSentDropped', { wps: v.dropped.join(', ') }) : t('swarmOut.plan.allSent');
  const detail = shown ? by.get(shown) : undefined;
  return (
    <div className="pb-3.5 mb-4 border-b border-[var(--color-border)] last:border-b-0 last:mb-0" data-testid="so-plan" data-plan={plan.plan}>
      <div className="flex items-baseline gap-2 min-w-0">
        <b className="font-semibold text-[13.5px] truncate">{title ?? plan.title}</b>
        <span className={`text-[12px] whitespace-nowrap ${muted}`}>
          {t('swarmOut.plan.meta', { count: plan.packages.length })} · {t('swarmOut.plan.longest', { dur: planDuration(plan.longest.seconds) })}
        </span>
      </div>
      <div className={`mt-1 mb-2.5 text-[13px] ${v.kind === 'done' || v.kind === 'sent' ? `font-normal ${muted}` : 'font-semibold'}`}
        style={v.kind === 'you' ? { color: TONE_VAR.attention } : undefined} data-testid="so-plan-verdict" data-kind={v.kind}>
        {verdict}
      </div>
      {plan.error && <div className={`text-[12px] mb-1.5 ${muted}`}>{t('swarmOut.plan.unreadable', { why: plan.error })}</div>}
      <ErrorBoundary fallback={null}>
        <Suspense fallback={null}>
          <PlanGraph plan={plan} runs={runs} open={shown} label={title ?? plan.title}
            onPick={(pkg) => (pkg.sent && pkg.dispatch_id ? onOpenRun(pkg.dispatch_id) : setShown((s) => (s === pkg.wp ? null : pkg.wp)))} />
        </Suspense>
      </ErrorBoundary>
      {detail && !detail.sent && (
        <div className={`mt-2 ml-5 px-2.5 py-2 rounded-lg bg-[var(--color-bg-chrome)] text-[12px] whitespace-pre-wrap break-words ${muted}`}
          data-testid="so-plan-detail">
          <div className={dim}>{detail.dropped ? droppedWord(t, detail, t('sessionRuns.wakeSep')) : t('swarmOut.plan.notSent')}</div>
          <div><b className="font-semibold text-[var(--color-text)]">{t('swarmOut.plan.task')}</b>  {detail.task}</div>
          <div><b className="font-semibold text-[var(--color-text)]">{t('swarmOut.plan.acceptance')}</b>  {detail.acceptance}</div>
        </div>
      )}
    </div>
  );
}

