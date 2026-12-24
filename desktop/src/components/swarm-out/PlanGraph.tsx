/**
 * PlanGraph — a dispatch plan drawn as its DAG (design
 * docs/design/2026-11-30-plan-dag-in-chat.md §4.4-4.6; mock r2 next to it). One drawing,
 * three places: a plan card in a chat (PlanCard), a folded group on the run board
 * (RunGroup) and a Swarm Run card's plan (PlanView).
 *
 * Each package is a node, each ``after`` an edge (planLayout: rows are the backend's
 * layers, the packages nothing connects a band of their own). A node is a dot and words,
 * no fill and no outline: a package not sent has a dashed frame, the one that waits on
 * the person (runReview.waitsOnPerson, through ``packageWaitsOnPerson``) the amber ring,
 * and nothing else is amber but "not sure it went out" (``nodeLook``). Where the plan view
 * and a package's run row disagree, the row wins (it is read more often); until the row
 * is listed the plan's state stands. A poll changes colours and words, never a place:
 * places come from the structure (ids, layers, ``after``) and the width only, and the
 * leading done rows of a long chain fold once, when the graph mounts.
 *
 * A click on a package that went out opens its big card (``onPick``, the caller's
 * RunOverlay), on one not sent shows its task (the caller's detail). Hovering a node
 * thickens its edges.
 */
import { useLayoutEffect, useMemo, useRef, useState, type CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';
import type { TFunction } from 'i18next';
import type { DispatchPlanPackage, DispatchPlanView, SwarmOutRun, SwarmOutStage } from '../../services/swarmOut';
import { packageWaitsOnPerson, planDuration } from './PlanView';
import { foldedLayers, planLayout, structureKey } from './planLayout';
import { DROPPED_GLYPH, droppedWord, isDroppedPkg, stageOf, stageWord } from './stage';
import { TONE_VAR, type Tone } from './tone';

/** the width drawn before the graph's own is measured (and where nothing measures) */
const DEFAULT_W = 640;
/** .so-pg's padding on each side: room for a node's focus ring inside the scroll box */
const INSET = 3;

export type DotKind = Tone | 'hollow' | 'hollow-attention';

export interface NodeLook {
  dot: DotKind;
  /** the state in words, and the tone it takes (null: muted) */
  word: string;
  tone: Tone | null;
  /** not sent: the dashed frame */
  ghost: boolean;
  /** waits on the person: the amber ring */
  you: boolean;
  /** a compact node's state when its dot alone would say it by colour (WCAG 1.4.1):
   *  done ✓, closed –, stopped ■, not sent or upstream closed ✕, dropped ⊘, not sure ? */
  glyph: string | null;
  /** the package's stage as drawn (sent ones) */
  stage: SwarmOutStage | null;
}

/** A package of this call that did not go out (a plan card's block). */
export interface NotSentMark { wp: string; maybeSent: boolean }

function w(t: TFunction, key: string, fallback: string, vars: Record<string, unknown> = {}): string {
  const out = t(key, { ...vars, defaultValue: fallback });
  return typeof out === 'string' && out !== key ? out : fallback;
}

/** How a package is drawn (design §4.5, one table for every stage). Only a wait on the
 *  person is amber, besides "not sure it went out"; a package the agent handles
 *  (``needs_answer`` / ``awaiting`` it answers for) runs blue, a closed one is red since
 *  it holds up its downstream, a done one has only a green dot. A dropped one (discarded
 *  on purpose, or not sent behind discarded ones) has ended: grey, its reason as the
 *  word, ⊘ when compact. */
export function nodeLook(t: TFunction, p: DispatchPlanPackage, rows: Map<string, SwarmOutRun>, notSent?: NotSentMark): NodeLook {
  const sep = w(t, 'sessionRuns.wakeSep', ', ');
  if (p.sent) {
    const row = p.dispatch_id ? rows.get(p.dispatch_id) : undefined;
    const stage: SwarmOutStage = row ? stageOf(row)
      : p.state === 'done' ? 'accepted' : p.state === 'closed' ? 'closed' : ((p.stage as SwarmOutStage | null) || 'running');
    const why = row?.why ?? null;
    const base = { ghost: false, glyph: null, stage };
    if (packageWaitsOnPerson(p, rows)) {
      return { ...base, dot: 'attention', word: stageWord(t, stage, why), tone: 'attention', you: true };
    }
    if (stage === 'accepted') return { ...base, dot: 'ok', word: w(t, 'chat.swarmOut.plan.node.done', 'Done'), tone: null, you: false, glyph: '✓' };
    // discarded on purpose: ended, nothing to decide (the row, read more often, still wins:
    // a row that is not closed means the plan's view is behind it)
    if (stage === 'closed' && isDroppedPkg(p, row)) return { ...base, dot: 'unknown', word: droppedWord(t, p, sep), tone: null, you: false, glyph: DROPPED_GLYPH };
    if (stage === 'closed') return { ...base, dot: 'error', word: stageWord(t, stage, why), tone: 'error', you: false, glyph: '–' };
    if (stage === 'stopped') return { ...base, dot: 'error', word: stageWord(t, stage, why), tone: 'error', you: false, glyph: '■' };
    if (stage === 'needs_answer') {
      return { ...base, dot: 'busy', word: w(t, 'chat.swarmOut.plan.node.answering', 'Being answered'), tone: null, you: false };
    }
    if (stage === 'awaiting') return { ...base, dot: 'busy', word: stageWord(t, stage, why), tone: null, you: false };
    const again = p.dispatches > 1 ? ` · ${w(t, 'swarmOut.group.attempt', `attempt ${p.dispatches}`, { n: p.dispatches })}` : '';
    return { ...base, dot: 'busy', word: stageWord(t, 'running', why) + again, tone: null, you: false };
  }
  const base = { ghost: true, you: false, glyph: null, stage: null };
  // never to go out: every upstream that closed was discarded on purpose. It wins over
  // this call's "did not go out" (an old send attempt, nothing left to retry), never over
  // "not sure it went out" (it may be running on a Hive)
  if (p.dropped && !notSent?.maybeSent) return { ...base, dot: 'hollow', word: droppedWord(t, p, sep), tone: null, glyph: DROPPED_GLYPH };
  if (notSent) {
    return notSent.maybeSent
      ? { ...base, dot: 'hollow-attention', word: w(t, 'chat.swarmOut.plan.node.unsure', 'Not sure it went out'), tone: 'attention', glyph: '?' }
      : { ...base, dot: 'hollow', word: w(t, 'chat.swarmOut.plan.node.notSent', 'Did not go out'), tone: 'error', glyph: '✕' };
  }
  if (p.state === 'ready') return { ...base, dot: 'hollow', word: w(t, 'chat.swarmOut.plan.node.ready', 'Ready to dispatch'), tone: null };
  if (p.state === 'upstream_closed') {
    return { ...base, dot: 'hollow', tone: 'error', glyph: '✕',
      word: w(t, 'chat.swarmOut.plan.node.upstreamClosed', `upstream ${(p.closed_upstream ?? []).join(sep)} discarded`, { wps: (p.closed_upstream ?? []).join(sep) }) };
  }
  return { ...base, dot: 'hollow', tone: null,
    word: w(t, 'chat.swarmOut.plan.node.waits', `waits for ${(p.waits_for ?? []).join(sep)}`, { wps: (p.waits_for ?? []).join(sep) }) };
}

function dotStyle(d: DotKind): CSSProperties {
  // muted, not dim: on a compact node the ring is what says "not sent" (WCAG 1.4.11)
  if (d === 'hollow') return { background: 'transparent', boxShadow: 'inset 0 0 0 1.5px var(--color-text-muted)' };
  if (d === 'hollow-attention') return { background: 'transparent', boxShadow: `inset 0 0 0 1.5px ${TONE_VAR.attention}` };
  return { background: TONE_VAR[d] };
}

/** The package ids of *plan* in the order the graph reads (rows top down, left to
 *  right, then the band): the big card's J / K walk. */
export function graphOrder(plan: DispatchPlanView): string[] {
  return planLayout(plan.packages, DEFAULT_W).order;
}

export function PlanGraph({ plan, runs, onPick, open = null, notSent = [], width, label }: {
  plan: DispatchPlanView;
  /** the runs answer's rows (the shared poll): each sent package's live stage */
  runs: SwarmOutRun[];
  onPick: (p: DispatchPlanPackage) => void;
  /** the package not sent whose task is shown under the graph */
  open?: string | null;
  /** this call's packages that did not go out (a plan card) */
  notSent?: NotSentMark[];
  /** a fixed width (tests); else the graph's own, measured */
  width?: number;
  /** the group's name for assistive technology (default: the plan's title) */
  label?: string;
}) {
  const { t } = useTranslation();
  const ref = useRef<HTMLDivElement>(null);
  const [measured, setMeasured] = useState(0);
  const [hot, setHot] = useState<string | null>(null);
  // the leading done rows of a long chain: decided once, when the graph mounts
  const [fold] = useState(() => foldedLayers(plan.packages));
  const [unfolded, setUnfolded] = useState(false);
  useLayoutEffect(() => {
    if (width != null) return undefined;
    const el = ref.current;
    if (!el) return undefined;
    const read = () => setMeasured(el.clientWidth - 2 * INSET);
    read();
    if (typeof ResizeObserver === 'undefined') return undefined;
    let raf = 0;
    const ro = new ResizeObserver(() => { cancelAnimationFrame(raf); raf = requestAnimationFrame(read); });
    ro.observe(el);
    return () => { ro.disconnect(); cancelAnimationFrame(raf); };
  }, [width]);
  const W = width ?? (measured > 0 ? measured : DEFAULT_W);
  const hidden = fold && !unfolded ? fold.wps : [];
  const key = structureKey(plan.packages);
  // the layout runs only when the structure or the width changes: never on a poll or a token
  const L = useMemo(() => planLayout(plan.packages, W, new Set(hidden)),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [key, W, hidden.join(',')]);
  const rows = new Map(runs.map((r) => [r.dispatch_id, r]));
  const by = new Map(plan.packages.map((p) => [p.wp, p]));
  const missed = new Map(notSent.filter((n) => !by.get(n.wp)?.sent).map((n) => [n.wp, n]));
  const looks = new Map(plan.packages.map((p) => [p.wp, nodeLook(t, p, rows, missed.get(p.wp))]));
  const sep = w(t, 'sessionRuns.wakeSep', ', ');
  return (
    <div ref={ref} className="so-pg" role="group" aria-label={label ?? plan.title} data-testid="so-plan-graph"
      data-compact={L.compact || undefined}>
      {fold && (
        <button type="button" className="so-pg-fold" data-testid="so-pg-fold" aria-expanded={unfolded}
          onClick={() => setUnfolded((u) => !u)}>
          {w(t, unfolded ? 'chat.swarmOut.plan.foldHide' : 'chat.swarmOut.plan.foldShow',
            `✓ layers ${fold.from}–${fold.to}: ${fold.wps.length} packages done`, { from: fold.from, to: fold.to, count: fold.wps.length })}
        </button>
      )}
      <div className="so-pg-canvas" style={{ width: L.width, height: L.height }}>
        <svg width={L.width} height={L.height} aria-hidden="true">
          {L.paths.map((e) => {
            const done = looks.get(e.u)?.stage === 'accepted';
            const lit = hot != null && (e.u === hot || e.v === hot);
            return (
              <path key={`${e.u}>${e.v}`} d={e.d} data-testid="so-pg-edge" data-u={e.u} data-v={e.v} data-done={done || undefined}
                className={`so-pg-edge ${done ? 'so-pg-edge--done' : 'so-pg-edge--pending'}${lit ? ' so-pg-edge--hot' : ''}`} />
            );
          })}
        </svg>
        {L.order.map((id) => {
          const b = L.box.get(id);
          const p = by.get(id);
          const k = looks.get(id);
          if (!b || !p || !k) return null;
          const compact = L.compact && !b.free;
          const marks = [p.early?.length ? t('swarmOut.plan.early', { wps: p.early.join(sep) }) : null,
            p.closed_later?.length ? t('swarmOut.plan.closedLater', { wps: p.closed_later.join(sep) }) : null].filter(Boolean) as string[];
          const time = p.seconds != null ? planDuration(p.seconds) : null;
          const cls = ['so-pg-node', k.ghost && 'so-pg-node--ghost', k.you && 'so-pg-node--you',
            open === id && 'so-pg-node--open', compact && 'so-pg-node--compact'].filter(Boolean).join(' ');
          const mark = marks.length > 0 && <span className="so-pg-mark" title={marks.join('\n')} data-testid="so-plan-mark">!</span>;
          const dot = <span aria-hidden className="so-pg-dot" style={dotStyle(k.dot)} data-testid="so-plan-dot" data-dot={k.dot} />;
          return (
            <button key={id} type="button" className={cls} data-testid="so-plan-pkg" data-wp={id} data-state={p.state}
              data-you={k.you || undefined} data-compact={compact || undefined}
              style={{ left: b.x, top: b.y, width: b.w, height: b.h }}
              aria-label={[w(t, 'chat.swarmOut.plan.node.aria', `${id} ${p.title}, ${k.word}`, { wp: id, title: p.title, state: k.word }),
                ...marks].join('; ')}
              aria-expanded={!p.sent ? open === id : undefined}
              title={[`${id} · ${p.title}`, k.word, ...marks].join('\n')}
              onClick={() => onPick(p)} onMouseEnter={() => setHot(id)} onMouseLeave={() => setHot(null)}
              onFocus={() => setHot(id)} onBlur={() => setHot(null)}>
              {compact ? (
                <>{dot}<span className="so-wp">{id}</span>{k.glyph && <span className="so-pg-glyph" data-testid="so-pg-glyph">{k.glyph}</span>}{mark}</>
              ) : (
                <>
                  <span className="so-pg-l1">{dot}<span className="so-wp">{id}</span><span className="so-pg-title">{p.title}</span>{mark}</span>
                  <span className="so-pg-l2">
                    <span className="so-pg-word" data-testid="so-pg-word" data-tone={k.tone ?? 'muted'}
                      style={k.tone ? { color: TONE_VAR[k.tone] } : undefined}>{k.word}</span>
                    {time && <span className="so-pg-time">{time}</span>}
                  </span>
                </>
              )}
            </button>
          );
        })}
      </div>
    </div>
  );
}
