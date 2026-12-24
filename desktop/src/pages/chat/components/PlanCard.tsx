/**
 * PlanCard — a dispatch plan in the chat (design docs/design/2026-11-30-plan-dag-in-chat.md
 * §4.3-4.7; mock r2 next to it). The block is the backend's (core/swarm_out_plan_card):
 * written after the call that wrote or sent the plan, from the plan and dispatch records,
 * never from model text; it holds ids and what that call did. Everything else is read
 * live: the plan by its id (runsPoll.usePlanView, GET /swarm-out/plans?plan=) and each sent
 * package's run from the shared runs poll, so every card of one plan says the same.
 *
 * It answers three decisions: is anything mine to do, is the work moving, where is it
 * stuck. So, in DispatchCard's frame, five zones:
 *  1. the head bar: what this call did (the only "this time" on the card) and when;
 *  2. the plan's title, "N packages · longest chain", and one line (PlanView.planVerdict):
 *     amber and bold only when a package waits on the person;
 *  3. the graph (PlanGraph); a package not sent shows its task and acceptance under it;
 *  4. one muted exception row when a package went without uncommitted files here;
 *  5. the footer: the plan's id, "View in Canvas" (this session answers for the plan) and
 *     "View in Swarm Out"; none in a read-only preview.
 * A compact block (the plan's second card in one turn) is its head bar only.
 * A click on a package that went out opens its big card (RunOverlay, J / K walking the
 * plan's sent packages in the graph's order). Memoized on the block's id: a streamed
 * token never renders it again.
 */
import { memo, useContext, useEffect, useMemo, useRef, useState, type ComponentProps, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { SwarmOutPlanContent } from '../../../types';
import type { DispatchPlanAttempt, DispatchPlanPackage } from '../../../services/swarmOut';
import { reloadPlan, usePlanView, useSharedRuns } from '../../../components/swarm-out/runsPoll';
import { PlanGraph, graphOrder } from '../../../components/swarm-out/PlanGraph';
import { structureKey } from '../../../components/swarm-out/planLayout';
import { planDuration, planVerdict } from '../../../components/swarm-out/PlanView';
import { droppedWord } from '../../../components/swarm-out/stage';
import { RunOverlay } from '../../../components/swarm-out/RunOverlay';
import { TONE_VAR } from '../../../components/swarm-out/tone';
import { getOverlayCtxBridge } from '../../../components/layout/overlayRegistry';
import { openCanvasRuns } from '../../../utils/canvasRuns';
import { ReadOnlyContext } from '../readOnlyContext';
import { tf } from '../tf';
import { BAR, BOX, TONE_TEXT, reloadRunsPoll } from './DispatchCard';

const muted = 'text-[var(--color-text-muted)]';
const dim = 'text-[var(--color-text-dim)]';

function clock(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
}

/** "W1, W2", or a range from four on ("W9–W14"), as the run board names a group's packages. */
function named(t: TFunction, wps: string[]): string {
  return wps.length > 3 ? `${wps[0]}–${wps[wps.length - 1]}` : wps.join(tf(t, 'sessionRuns.wakeSep', ', '));
}

/** What this call did, in the head bar (design §4.3 point 1). */
function headOf(t: TFunction, b: SwarmOutPlanContent): ReactNode {
  const k = (key: string, fallback: string, vars?: Record<string, string | number>) => tf(t, `chat.swarmOut.plan.${key}`, fallback, vars);
  const sent = b.sent.map((s) => s.wp);
  const unsure = b.notSent.filter((n) => n.maybeSent).map((n) => n.wp);
  const failed = b.notSent.filter((n) => !n.maybeSent).map((n) => n.wp);
  if (b.did === 'wrote') return <span className={TONE_TEXT.ok}>{k('wrote', '✓ Plan written · nothing dispatched yet')}</span>;
  if (b.did === 'rewrote') return <span className={TONE_TEXT.ok}>{k('rewrote', '✓ Plan rewritten')}</span>;
  if (b.did === 'unsure' || unsure.length) {
    const wps = named(t, unsure.length ? unsure : sent);
    return <span className={TONE_TEXT.attention} data-tone="attention">{wps
      ? k('unsure', `? Not sure it was dispatched: ${wps}`, { wps })
      : k('unsureNone', '? Not sure it was dispatched')}</span>;
  }
  if (!sent.length) return <span className={TONE_TEXT.error}>{k('none', `✕ Did not go out: ${named(t, failed)}`, { wps: named(t, failed) })}</span>;
  if (failed.length) {
    return (
      <>
        <span className={TONE_TEXT.ok}>{k('sentPart', `✓ Dispatched ${named(t, sent)}`, { wps: named(t, sent) })}</span>
        <span className={dim}> · </span>
        <span className={TONE_TEXT.error}>{k('failedPart', `✕ ${named(t, failed)} did not go out`, { wps: named(t, failed) })}</span>
      </>
    );
  }
  const again = Math.max(...b.sent.map((s) => s.attempt));
  return <span className={TONE_TEXT.ok}>{again > 1
    ? k('again', `↻ Dispatched ${named(t, sent)} again · attempt ${again}`, { wps: named(t, sent), n: again })
    : k('sent', `✓ Dispatched ${named(t, sent)} to Hives`, { wps: named(t, sent) })}</span>;
}

/** The big card with its own clock: only an open one ticks (a card in the history does not). */
export function TimedOverlay(props: Omit<ComponentProps<typeof RunOverlay>, 'now'>) {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 30_000);
    return () => window.clearInterval(timer);
  }, []);
  return <RunOverlay {...props} now={now} />;
}

function PlanCardView({ block, sessionId }: { block: SwarmOutPlanContent; sessionId?: string }) {
  const { t } = useTranslation();
  const k = (key: string, fallback: string, vars?: Record<string, string | number>) => tf(t, `chat.swarmOut.plan.${key}`, fallback, vars);
  const readOnly = useContext(ReadOnlyContext);
  const bridge = getOverlayCtxBridge();
  // a compact card subscribes too: it draws no graph, but its call's packages must reach
  // the graph above it
  const { data: plan, failed } = usePlanView(block.planId);
  const runsAnswer = useSharedRuns(!block.compact && !!plan && plan.packages.some((p) => p.sent)).data;
  const runs = runsAnswer?.runs ?? [];
  const [shown, setShown] = useState<string | null>(null);
  const [openRun, setOpenRun] = useState<string | null>(null);
  // an answer read before this call sent its packages (a card mounted within FRESH_MS of
  // the last read, a read in flight, a plan no package of which was out): read it again,
  // once, so every card of the plan shows what this call sent
  const reread = useRef(false);
  useEffect(() => {
    if (!plan || reread.current) return;
    const out = new Set(plan.packages.filter((p) => p.sent).map((p) => p.wp));
    if (block.sent.some((s) => !out.has(s.wp))) {
      reread.current = true;
      reloadPlan(block.planId);
    }
  }, [plan, block.sent, block.planId]);
  const bar = (
    <div data-testid="plan-card-bar" className={block.compact && !block.dirty.length ? BAR.replace('border-b ', '') : BAR}>
      <span className="min-w-0 truncate normal-case tracking-normal">{headOf(t, block)}</span>
      {block.compact && <span className={`normal-case tracking-normal font-normal ${dim}`} data-testid="plan-card-above">{k('above', "· the plan's graph is above")}</span>}
      <span className="ml-auto pl-3 whitespace-nowrap normal-case tracking-normal font-normal">{clock(block.at)}</span>
    </div>
  );
  const exceptions = block.dirty.length > 0 && (
    <div data-testid="plan-card-dirty" className={`px-3.5 text-[12.5px] ${muted} ${block.compact ? 'py-[9px]' : 'pb-3.5 -mt-1'}`}>
      {block.dirty.map((d) => <div key={d.wp}>{k('dirty', `⚠ ${d.wp}: ${d.count} uncommitted files here were not sent`, { wp: d.wp, count: d.count })}</div>)}
    </div>
  );
  // the big card's walk and labels: the plan's sent packages, in the graph's reading order
  // (the order is laid out only when the structure changes, never on a poll)
  const key = plan ? structureKey(plan.packages) : '';
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const reading = useMemo(() => (plan ? graphOrder(plan) : []), [key]);
  const walk = useMemo(() => {
    if (!plan) return { order: [] as string[], places: new Map<string, { plan: string; wp: string }>(), attempts: new Map<string, DispatchPlanAttempt[]>() };
    const by = new Map(plan.packages.map((p) => [p.wp, p]));
    const order = reading.map((wp) => by.get(wp)).filter((p): p is DispatchPlanPackage => !!p?.sent && !!p.dispatch_id)
      .map((p) => p.dispatch_id as string);
    const places = new Map<string, { plan: string; wp: string }>();
    const attempts = new Map<string, DispatchPlanAttempt[]>();
    for (const p of plan.packages) {
      for (const a of p.attempts ?? []) {
        places.set(a.dispatch_id, { plan: plan.title, wp: p.wp });
        attempts.set(a.dispatch_id, p.attempts ?? []);
      }
      if (p.dispatch_id) places.set(p.dispatch_id, { plan: plan.title, wp: p.wp });
    }
    return { order, places, attempts };
  }, [plan, reading]);

  if (block.compact) {
    return <div data-testid="plan-card" data-compact="true" data-plan={block.planId} className={BOX}>{bar}{exceptions}</div>;
  }
  const rows = new Map(runs.map((r) => [r.dispatch_id, r]));
  const v = plan ? planVerdict(plan, rows) : null;
  const sep = tf(t, 'sessionRuns.wakeSep', ', ');
  const verdict = !plan || !v ? null
    : v.kind === 'you' ? t('swarmOut.plan.waitsYou', { wp: v.wps.join(sep) })
      : v.kind === 'done' ? (v.dropped ? t('swarmOut.plan.allEnded', { count: plan.packages.length, dropped: v.dropped })
        : t('swarmOut.plan.allDone', { count: plan.packages.length }))
        : v.kind === 'ready' ? t('swarmOut.plan.ready', { wps: v.wps.join(sep) })
          : v.kind === 'next' ? t('swarmOut.plan.next', { wp: v.wp, wps: v.wps.join(sep) })
            : v.kind === 'closed' ? t('swarmOut.plan.closedNext', { wp: v.wp, wps: v.wps.join(sep) })
              : v.dropped.length ? t('swarmOut.plan.allSentDropped', { wps: v.dropped.join(sep) }) : t('swarmOut.plan.allSent');
  const detail = shown && plan ? plan.packages.find((p) => p.wp === shown && !p.sent) : undefined;
  const missed = detail ? block.notSent.find((n) => n.wp === detail.wp) : undefined;
  const canCanvas = !readOnly && !!sessionId && !!plan && plan.owner === sessionId;
  return (
    <div data-testid="plan-card" data-plan={block.planId} className={BOX}>
      {bar}
      <div className="px-3.5 pt-3.5">
        <div className="min-w-0 break-words">
          <span data-testid="plan-card-title" className="text-[15px] font-semibold text-[var(--color-text)]">{plan?.title ?? block.title}</span>
          {plan && (
            <span className={`ml-2 text-[12px] whitespace-nowrap ${muted}`}>
              {t('swarmOut.plan.meta', { count: plan.packages.length })} · {t('swarmOut.plan.longest', { dur: planDuration(plan.longest.seconds) })}
            </span>
          )}
        </div>
        {verdict && v && (
          <div data-testid="plan-card-verdict" data-kind={v.kind}
            className={`mt-[3px] text-[13px] ${v.kind === 'you' ? 'font-semibold' : v.kind === 'done' || v.kind === 'sent' ? `font-normal ${muted}` : 'font-normal text-[var(--color-text)]'}`}
            style={v.kind === 'you' ? { color: TONE_VAR.attention } : undefined}>{verdict}</div>
        )}
      </div>
      <div className="px-3.5 py-[18px]">
        {plan ? (
          <PlanGraph plan={plan} runs={runs} open={shown} notSent={block.notSent}
            onPick={(p) => (p.sent && p.dispatch_id ? setOpenRun(p.dispatch_id) : setShown((s) => (s === p.wp ? null : p.wp)))} />
        ) : (
          <div data-testid="plan-card-unread" className={`text-[12.5px] ${muted}`}>
            {failed && <div>{k('unreadable', "This plan's graph cannot be drawn")}</div>}
            {block.sent.length > 0 && <div className={dim}>{k('sentNow', `Sent this time: ${named(t, block.sent.map((s) => s.wp))}`, { wps: named(t, block.sent.map((s) => s.wp)) })}</div>}
          </div>
        )}
        {detail && (
          <div className={`mt-3 px-2.5 py-2 rounded-lg bg-[var(--color-bg-chrome)] text-[12px] whitespace-pre-wrap break-words ${muted}`}
            data-testid="plan-card-detail" data-wp={detail.wp}>
            {missed?.detail && <div className="text-[var(--color-text-secondary)]">{missed.detail}</div>}
            <div className={dim}>{missed?.maybeSent ? k('unsureDetail', 'Not sure it went out: look in Swarm Out before dispatching it again')
              : detail.dropped ? droppedWord(t, detail, sep) : t('swarmOut.plan.notSent')}</div>
            <div><b className="font-semibold text-[var(--color-text)]">{t('swarmOut.plan.task')}</b>  {detail.task}</div>
            <div><b className="font-semibold text-[var(--color-text)]">{t('swarmOut.plan.acceptance')}</b>  {detail.acceptance}</div>
          </div>
        )}
      </div>
      {exceptions}
      {/* wraps: in a narrow chat column (Swarm Out's, beside an open Canvas) the buttons go
          to a second line instead of running past the card's edge */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-[var(--color-border)] px-3.5 py-[9px]">
        <span className={`text-[12.5px] ${muted}`}>{k('id', 'Plan')} <span className="font-mono text-[12.5px]">{block.planId}</span></span>
        <span className="flex-1" />
        {canCanvas && (
          <button type="button" data-testid="plan-card-canvas" className="btn-sm btn-secondary" onClick={() => openCanvasRuns({ sessionId: sessionId as string })}>
            ⬡ {tf(t, 'sessionRuns.viewInCanvas', 'View in Canvas')}
          </button>
        )}
        {!readOnly && bridge.showSwarmOut && (
          <button type="button" data-testid="plan-card-swarm-out" className="btn-sm btn-secondary" onClick={() => bridge.showSwarmOut?.()}>
            {tf(t, 'chat.swarmOut.dispatch.view', 'View in Swarm Out')}
          </button>
        )}
      </div>
      {openRun && (
        <TimedOverlay runs={runs} asks={runsAnswer?.asks ?? []} answered={runsAnswer?.answered ?? []}
          order={walk.order.includes(openRun) ? walk.order : [openRun]} walk="runs" id={openRun}
          places={walk.places} attempts={walk.attempts}
          onSelect={(id) => setOpenRun(id)} onSettled={() => undefined} onClose={() => setOpenRun(null)} onReload={reloadRunsPoll} />
      )}
    </div>
  );
}

/** The card, drawn again only when its block (by its backend id) or the chat's session changes. */
export const PlanCard = memo(PlanCardView, (a, b) => a.block.cardId === b.block.cardId
  && a.block.compact === b.block.compact && a.sessionId === b.sessionId);
