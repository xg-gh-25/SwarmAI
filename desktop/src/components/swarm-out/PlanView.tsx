/**
 * PlanView — one dispatch plan, as a conductor's work graph (design
 * docs/design/2026-11-30-session-dispatch-plan.md §4.6; mock
 * docs/design/2026-11-30-session-dispatch-plan-mock.html).
 *
 * A Swarm Run card's plan (its lead run's, SwarmRunCard). The run boards draw a plan as a
 * group of its runs instead (RunGroup, design docs/design/2026-11-30-runs-grouped-by-plan.md
 * §4.3), with ``PlanLayers`` (this graph's rows) when a group is folded. It answers two
 * questions only: is the work moving, and is anything mine to do? So:
 *  - a head line: the plan's name · N packages · how long its longest chain has taken;
 *  - one line that stands out (``planVerdict``): a package that waits on the person, in
 *    the amber of runReview.waitsOnPerson (only the person's waits count; a wait on the
 *    agent or the Hive never turns it amber), else the next step ("Ready to dispatch: W7",
 *    "Next: W8 waits for W6"), else that every package is done;
 *  - one row per layer, each package a small label (its id, the start of its title, a
 *    status dot; "waits for W1" on one not sent, "← W1" on one that went out, so a child's
 *    dependencies stay on the Swarm Run card after it is dispatched). "Sent before its
 *    upstream" and "upstream closed later" are one small mark, explained on hover.
 * A click on a package that went out opens its big card (the caller's RunOverlay); on one
 * not sent it shows that package's task and acceptance. Everything else is grey. The
 * graph, states and marks are the backend's (GET /swarm-out/plans): nothing is computed
 * here but which colour a dot takes and which line stands out.
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { swarmOutService, type DispatchPlanPackage, type DispatchPlanView, type SwarmOutRun } from '../../services/swarmOut';
import { waitsOnPerson } from './runReview';
import { TONE_VAR } from './tone';

const muted = 'text-[var(--color-text-muted)]';
const dim = 'text-[var(--color-text-dim)]';
/** how often a mounted plan is read again (a plan changes when one of its runs does) */
export const PLANS_POLL_MS = 15_000;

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
  | { kind: 'done' }
  | { kind: 'ready'; wps: string[] }
  | { kind: 'next'; wp: string; wps: string[] }
  | { kind: 'closed'; wp: string; wps: string[] }
  | { kind: 'sent' };

/** The one line that stands out (see the header). */
export function planVerdict(plan: DispatchPlanView, rows: Map<string, SwarmOutRun>): PlanVerdict {
  const you = plan.packages.filter((p) => packageWaitsOnPerson(p, rows)).map((p) => p.wp);
  if (you.length) return { kind: 'you', wps: you };
  if (plan.done) return { kind: 'done' };
  if (plan.ready.length) return { kind: 'ready', wps: plan.ready };
  const waiting = plan.packages.find((p) => p.state === 'waiting');
  if (waiting) return { kind: 'next', wp: waiting.wp, wps: waiting.waits_for ?? [] };
  const shut = plan.packages.find((p) => p.state === 'upstream_closed');
  if (shut) return { kind: 'closed', wp: shut.wp, wps: shut.closed_upstream ?? [] };
  return { kind: 'sent' };
}

function dotOf(p: DispatchPlanPackage, you: boolean): React.CSSProperties {
  if (you) return { background: TONE_VAR.attention };
  if (p.state === 'done') return { background: TONE_VAR.ok };
  if (p.state === 'closed') return { background: TONE_VAR.error };
  if (p.state === 'sent') return { background: TONE_VAR.busy };
  return { background: 'transparent', boxShadow: 'inset 0 0 0 1.5px var(--color-text-dim)' };
}

function PackageLabel({ p, you, open, onClick }: { p: DispatchPlanPackage; you: boolean; open: boolean; onClick: () => void }) {
  const { t } = useTranslation();
  const join = (xs?: string[]) => (xs ?? []).join(', ');
  const tail = p.state === 'waiting' ? ` · ${t('swarmOut.plan.waitsFor', { wps: join(p.waits_for) })}`
    : p.state === 'upstream_closed' ? ` · ${t('swarmOut.plan.upstreamClosed', { wps: join(p.closed_upstream) })}` : '';
  const marks = [p.early?.length ? t('swarmOut.plan.early', { wps: join(p.early) }) : null,
    p.closed_later?.length ? t('swarmOut.plan.closedLater', { wps: join(p.closed_later) }) : null].filter(Boolean) as string[];
  const after = !tail && p.after.length ? `← ${p.after.join(', ')}` : null;
  return (
    <button type="button" onClick={onClick} aria-expanded={!p.sent ? open : undefined}
      title={[`${p.wp} · ${p.title}`, t(`swarmOut.plan.state.${p.state}`), ...marks].join('\n')}
      className={`btn-sm inline-flex items-center gap-1.5 max-w-[200px] rounded-full bg-[var(--color-bg-chrome)] hover:text-[var(--color-text)] ${you || open ? 'text-[var(--color-text)]' : muted}`}
      style={you ? { boxShadow: `inset 0 0 0 1px color-mix(in srgb, ${TONE_VAR.attention} 60%, transparent)` } : undefined}
      data-testid="so-plan-pkg" data-wp={p.wp} data-state={p.state} data-you={you || undefined}>
      <span aria-hidden className="w-[7px] h-[7px] rounded-full flex-none" style={dotOf(p, you)} data-testid="so-plan-dot" />
      <span className="truncate">
        <span className="font-semibold text-[var(--color-text)]">{p.wp}</span> {p.title}{tail}
        {after && <span className={dim} data-testid="so-plan-after"> {after}</span>}
      </span>
      {marks.length > 0 && <span className="font-bold" style={{ color: TONE_VAR.attention }} data-testid="so-plan-mark">!</span>}
    </button>
  );
}

/** The plan's graph, one row per layer, each package a small label (see the header). */
export function PlanLayers({ plan, runs, shown = null, onClick }: {
  plan: DispatchPlanView; runs: SwarmOutRun[]; shown?: string | null; onClick: (p: DispatchPlanPackage) => void;
}) {
  const rows = new Map(runs.map((r) => [r.dispatch_id, r]));
  const by = new Map(plan.packages.map((p) => [p.wp, p]));
  return (
    <>
      {plan.layers.map((wps, i) => (
        <div key={i} className="flex flex-wrap items-center gap-1.5 my-1" data-testid="so-plan-layer" data-layer={i}>
          <span className={`w-3.5 text-[11px] tabular-nums ${dim}`}>{i}</span>
          {wps.map((wp) => by.get(wp)).filter(Boolean).map((p) => {
            const pkg = p as DispatchPlanPackage;
            return (
              <PackageLabel key={pkg.wp} p={pkg} you={packageWaitsOnPerson(pkg, rows)} open={shown === pkg.wp}
                onClick={() => onClick(pkg)} />
            );
          })}
        </div>
      ))}
    </>
  );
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
    : v.kind === 'done' ? t('swarmOut.plan.allDone', { count: plan.packages.length })
      : v.kind === 'ready' ? t('swarmOut.plan.ready', { wps: v.wps.join(', ') })
        : v.kind === 'next' ? t('swarmOut.plan.next', { wp: v.wp, wps: v.wps.join(', ') })
          : v.kind === 'closed' ? t('swarmOut.plan.closedNext', { wp: v.wp, wps: v.wps.join(', ') })
            : t('swarmOut.plan.allSent');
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
      <PlanLayers plan={plan} runs={runs} shown={shown}
        onClick={(pkg) => (pkg.sent && pkg.dispatch_id ? onOpenRun(pkg.dispatch_id) : setShown((s) => (s === pkg.wp ? null : pkg.wp)))} />
      {detail && !detail.sent && (
        <div className={`mt-2 ml-5 px-2.5 py-2 rounded-lg bg-[var(--color-bg-chrome)] text-[12px] whitespace-pre-wrap break-words ${muted}`}
          data-testid="so-plan-detail">
          <div className={dim}>{t('swarmOut.plan.notSent')}</div>
          <div><b className="font-semibold text-[var(--color-text)]">{t('swarmOut.plan.task')}</b>  {detail.task}</div>
          <div><b className="font-semibold text-[var(--color-text)]">{t('swarmOut.plan.acceptance')}</b>  {detail.acceptance}</div>
        </div>
      )}
    </div>
  );
}

/** A plan whose packages are all done: one line in Recently done. */
export function PlanDoneLine({ plan }: { plan: DispatchPlanView }) {
  const { t } = useTranslation();
  return (
    <div className={`py-1.5 text-[12.5px] ${muted}`} data-testid="so-plan-done" data-plan={plan.plan}>
      <span style={{ color: TONE_VAR.ok }}>✓</span>{' '}
      {t('swarmOut.plan.doneLine', { title: plan.title, count: plan.packages.length, dur: planDuration(plan.longest.seconds) })}
    </div>
  );
}
