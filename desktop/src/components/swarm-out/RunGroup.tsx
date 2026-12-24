/**
 * RunGroup — one piece of work on the run board: the runs of one plan or one Swarm Run
 * (design docs/design/2026-11-30-runs-grouped-by-plan.md §4.3; mock
 * docs/design/2026-11-30-runs-grouped-by-plan-mock.html r3). The frame is quiet, read
 * against s_frontend-design's design-judgment (a card answers a decision): what waits on
 * the person is said by the run's own card (its amber bar and decide strip), never by
 * the frame, so nothing here is amber.
 *  - Head: an h3 (the plan's name; a Swarm Run's with a light "Swarm Run" before it), one
 *    progress figure (done / all not dropped, the dropped counted apart) with the longest
 *    chain's time; in the Swarm Out panel the session it came from is the head's hover
 *    title, not text.
 *  - Only a plan of two packages or more is a group: a one-package plan is its run's card
 *    (runGroups.boardPieces). Every title is shown without a tracker id (./title).
 *  - One line under it, only what the rail does not show (runGroups.groupLine); none
 *    when there is nothing to add. A package its agent discarded on purpose (``dropped``),
 *    and one not sent behind it, is never in it: the rail draws it muted as discarded
 *    with its reason (stage.droppedWord), never red.
 *  - The rail (a list in dependency order, the run waiting on the person first): a live
 *    package is today's RunningCard (the caller draws it: ``renderCard``), a done or
 *    closed one a line that opens its big card, one not sent a dashed placeholder that
 *    shows its task and acceptance in place. A dropped package (discarded on purpose, or
 *    not sent behind discarded ones) has ended: its line or placeholder is grey with its
 *    reason, never red. Each names what it waits for (← W1); "sent
 *    before its upstream" and "upstream closed later" are one small mark, said on hover.
 *  - Many packages: more than two done ones fold into one line, more than two not sent
 *    into one line, more than three running cards show three (the one waiting on the
 *    person first) and "N more running". A group nothing waits on the person in can be
 *    folded whole (its head, its line and the plan's DAG, PlanGraph: the drawing a chat's
 *    plan card has, design docs/design/2026-11-30-plan-dag-in-chat.md §4.8); the fold is
 *    kept per group.
 *  - A done plan of two packages or more is not a group: Recently done draws it as one
 *    row (``DonePlanRow``, ✓ when something of it was accepted, – when nothing was) that
 *    opens in place to the same lines (``Line``).
 *  - The plans with no live run and packages never sent are not groups either: the board
 *    folds them into one muted line (``UnsentPlans``) that opens in place to one line per
 *    plan; nothing in it is amber (their dispatching agent handles them).
 */
import { Suspense, lazy, useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { swarmOutService, type DispatchPlanView, type SwarmOutRun } from '../../services/swarmOut';
import { ErrorBoundary } from '../common/ErrorBoundary';
import { planDuration } from './PlanView';
import { ago, clock, stageLabel, stageOf } from './runReview';
import { DROPPED_GLYPH, droppedWord } from './stage';
import { groupLine, isDroppedItem, type GroupItem, type RunGroup, type UnsentPlan } from './runGroups';
import { displayTitle } from './title';
import { TONE_VAR } from './tone';
import { minutesText } from './where';

const muted = 'text-[var(--color-text-muted)]';
const dim = 'text-[var(--color-text-dim)]';
const FOLD_KEY = 'so-group-folded';
// the folded group's graph loads with the first folded group: the board itself (in the
// app's main chunk) does not carry the drawing; a drawing that fails to load leaves the
// group and the board standing (its own boundary)
const PlanGraph = lazy(() => import('./PlanGraph').then((m) => ({ default: m.PlanGraph })));

function readFolded(): Set<string> {
  try {
    const v = JSON.parse(window.localStorage.getItem(FOLD_KEY) ?? '[]');
    return new Set(Array.isArray(v) ? v.filter((x) => typeof x === 'string') : []);
  } catch {
    return new Set();
  }
}

/** Whether the group is folded, kept in localStorage by its key. */
function useFolded(key: string): [boolean, (v: boolean) => void] {
  const [folded, setFolded] = useState(() => readFolded().has(key));
  const set = useCallback((v: boolean) => {
    const all = readFolded();
    if (v) all.add(key); else all.delete(key);
    try { window.localStorage.setItem(FOLD_KEY, JSON.stringify([...all])); } catch { /* kept for this view only */ }
    setFolded(v);
  }, [key]);
  return [folded, set];
}

/** A Swarm Run's title when its plan was not read (its id until then). */
function useRunTitle(runId: string | null): string | null {
  const [title, setTitle] = useState<string | null>(null);
  useEffect(() => {
    if (!runId) return undefined;
    let gone = false;
    Promise.resolve().then(() => swarmOutService.swarmRun(runId))
      .then((v) => { if (!gone && v?.title) setTitle(v.title); }).catch(() => { /* its id stays */ });
    return () => { gone = true; };
  }, [runId]);
  return title;
}

export function WpChip({ wp }: { wp: string }) {
  return <span className="so-wp" data-testid="so-wp">{wp}</span>;
}

/** "← W1" and the small mark, after a package's title. */
export function AfterAndMark({ after, early, closedLater }: { after?: string[]; early?: string[]; closedLater?: string[] }) {
  const { t } = useTranslation();
  const sep = t('sessionRuns.wakeSep');
  const marks = [early?.length ? t('swarmOut.group.early', { wps: early.join(sep) }) : null,
    closedLater?.length ? t('swarmOut.group.closedLater', { wps: closedLater.join(sep) }) : null].filter(Boolean) as string[];
  return (
    <>
      {after && after.length > 0 && <span className={`text-small font-medium ml-1 ${dim}`} data-testid="so-after">← {after.join(sep)}</span>}
      {marks.length > 0 && <span className="ml-1 font-bold cursor-help text-[var(--color-text-secondary)]" title={marks.join('\n')}
        data-testid="so-mark">!</span>}
    </>
  );
}

/** A package that went out and is not live: done, closed, or sent with no row here; a
 *  click opens its big card when its row is in the answer. */
export function Line({ x, now, onOpen }: { x: Extract<GroupItem, { kind: 'line' }>; now: number; onOpen: (r: SwarmOutRun) => void }) {
  const { t } = useTranslation();
  const r = x.run;
  // ended on purpose: neutral, its reason said (the plan's word; a closed one is red)
  const dropped = isDroppedItem(x);
  const right = x.mark === 'ok'
    ? [(() => {
        const sec = x.pkg?.seconds ?? (r?.result?.ended_at ? (Date.parse(r.result.ended_at) - Date.parse(r.sent_at)) / 1000 : null);
        return sec != null ? t('swarmOut.group.used', { min: minutesText(Math.max(0, Math.round(sec / 60))) }) : null;
      })(), ago(x.pkg?.done_at ?? r?.settle?.settled?.at ?? r?.result?.ended_at, now)].filter(Boolean).join(' · ')
    : x.mark === 'off'
      ? [dropped && x.pkg ? droppedWord(t, x.pkg, t('sessionRuns.wakeSep'))
          : r ? stageLabel(stageOf(r), r.why) : t('swarmOut.plan.state.closed'),
        ago(r?.settle?.settled?.at ?? r?.result?.ended_at, now)].filter(Boolean).join(' · ')
      : t('swarmOut.group.sentNoRow');
  const mark = x.mark === 'ok' ? { c: TONE_VAR.ok, s: '✓' } : dropped ? { c: TONE_VAR.unknown, s: DROPPED_GLYPH }
    : x.mark === 'off' ? { c: 'var(--color-text-dim)', s: '–' } : { c: TONE_VAR.busy, s: '●' };
  const open = r ? () => onOpen(r) : undefined;
  return (
    <div role={open ? 'button' : undefined} tabIndex={open ? 0 : undefined} aria-haspopup={open ? 'dialog' : undefined}
      onClick={open} onKeyDown={open ? (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); } } : undefined}
      className={`flex items-center gap-2 px-2 py-1.5 -mx-2 rounded-lg text-body min-w-0 ${muted} ${open ? 'cursor-pointer hover:bg-[var(--color-hover)]' : ''}`}
      data-testid="so-group-line" data-wp={x.wp} data-mark={x.mark} data-dropped={dropped || undefined}>
      <span aria-hidden className="w-2.5 font-bold flex-none" style={{ color: mark.c }}>{mark.s}</span>
      <WpChip wp={x.wp} />
      <span className="truncate text-[var(--color-text-secondary)]" title={x.title}>{displayTitle(x.title)}</span>
      <AfterAndMark after={x.pkg?.after} early={x.pkg?.early} closedLater={x.pkg?.closed_later} />
      {/* a reason is the agent's own text: cut here, whole on hover */}
      <span className={`ml-auto pl-2 min-w-0 max-w-[60%] truncate tabular-nums ${dim}`} title={right} data-testid="so-group-right">{right}</span>
    </div>
  );
}

/** A done plan of two packages or more in Recently done (runGroups ``done``): one muted
 *  row, "✓ <title> · N runs · <end>" ("–" when nothing of it was accepted), a button that
 *  opens in place to its packages' lines (each opens its big card). Whether it is open is
 *  the caller's (in memory, per plan). */
export function DonePlanRow({ plan, lines, endAt, now, open, onToggle, onOpenRun, outcome = 'accepted' }: {
  plan: DispatchPlanView; lines: Extract<GroupItem, { kind: 'line' }>[]; endAt: number; now: number;
  open: boolean; onToggle: () => void; onOpenRun: (r: SwarmOutRun) => void;
  outcome?: 'accepted' | 'discarded';
}) {
  const { t } = useTranslation();
  const end = endAt > 0 ? clock(new Date(endAt).toISOString(), now) : '';
  const text = t('swarmOut.plan.doneLine', { title: displayTitle(plan.title), count: plan.packages.length });
  const ok = outcome === 'accepted';
  return (
    <div data-testid="so-plan-done" data-plan={plan.plan} data-open={open || undefined}>
      <button type="button" aria-expanded={open} onClick={onToggle} title={t(open ? 'swarmOut.plan.doneClose' : 'swarmOut.plan.doneOpen')}
        className={`w-full flex items-center gap-2 px-2.5 py-1.5 -mx-2.5 rounded-lg text-left text-body min-w-0 cursor-pointer hover:bg-[var(--color-hover)] ${muted}`}
        data-testid="so-plan-done-row" data-outcome={outcome}>
        <span aria-hidden className="w-2.5 font-bold flex-none" style={{ color: ok ? TONE_VAR.ok : 'var(--color-text-dim)' }}>{ok ? '✓' : '–'}</span>
        <span className="truncate text-[var(--color-text-secondary)]" title={plan.title} data-testid="so-plan-done-text">{text}</span>
        {end && <span className={`whitespace-nowrap tabular-nums ${dim}`} data-testid="so-plan-done-end">· {end}</span>}
        <span aria-hidden className={`ml-auto pl-2 flex-none ${dim}`}>{open ? '▾' : '▸'}</span>
      </button>
      {open && (
        <div className="pl-5 pb-1" data-testid="so-plan-done-lines">
          {lines.map((x) => <Line key={x.wp} x={x} now={now} onOpen={onOpenRun} />)}
        </div>
      )}
    </div>
  );
}

function Ghost({ x }: { x: Extract<GroupItem, { kind: 'ghost' }> }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const sep = t('sessionRuns.wakeSep');
  const p = x.pkg;
  // dropped: never to go out, its upstream discarded on purpose; neutral, nothing to decide
  const bad = p.state === 'upstream_closed' && !p.dropped;
  const right = p.dropped ? droppedWord(t, p, sep)
    : p.state === 'ready' ? t('swarmOut.group.ghostReady')
    : bad ? t('swarmOut.group.ghostClosed', { wps: (p.closed_upstream ?? []).join(sep) })
      : t('swarmOut.group.ghostWaits', { wps: (p.waits_for ?? []).join(sep) });
  return (
    <div>
      <div role="button" tabIndex={0} aria-expanded={open} onClick={() => setOpen((o) => !o)}
        onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setOpen((o) => !o); } }}
        className={`flex items-center gap-2 px-3 py-2 rounded-[10px] border border-dashed border-[var(--color-border)] text-body cursor-pointer min-w-0 ${dim} hover:text-[var(--color-text-muted)]`}
        data-testid="so-group-ghost" data-wp={x.wp} data-state={p.state} data-dropped={p.dropped || undefined}>
        <WpChip wp={x.wp} />
        <span className={`truncate ${muted}`} title={x.title}>{displayTitle(x.title)}</span>
        <AfterAndMark after={p.after} />
        <span className="ml-auto pl-2 min-w-0 max-w-[60%] truncate" style={bad ? { color: TONE_VAR.error } : undefined} title={right}
          data-testid="so-group-right">{right}</span>
      </div>
      {open && (
        <div className={`mt-1.5 px-2.5 py-2 rounded-lg bg-[var(--color-bg-chrome)] text-small whitespace-pre-wrap break-words ${muted}`}
          data-testid="so-group-ghost-detail">
          <div className={dim}>{p.dropped ? droppedWord(t, p, sep) : t('swarmOut.plan.notSent')}</div>
          <div><b className="font-semibold text-[var(--color-text)]">{t('swarmOut.plan.task')}</b>  {p.task}</div>
          <div><b className="font-semibold text-[var(--color-text)]">{t('swarmOut.plan.acceptance')}</b>  {p.acceptance}</div>
        </div>
      )}
    </div>
  );
}

function More({ text, onClick, testId }: { text: string; onClick: () => void; testId: string }) {
  return (
    <button type="button" onClick={onClick} data-testid={testId}
      className={`text-left text-small py-0.5 ${muted} hover:text-[var(--color-text-secondary)]`}>{text}</button>
  );
}

/** What the rail lists, with the folds of a long group (see the header). */
function railOf(items: GroupItem[], open: { done: boolean; ghost: boolean; run: boolean }) {
  const lines = items.filter((x) => x.kind === 'line' && x.mark === 'ok');
  const ghosts = items.filter((x) => x.kind === 'ghost');
  const runs = items.filter((x) => x.kind === 'run');
  const foldDone = !open.done && lines.length > 2;
  const foldGhost = !open.ghost && ghosts.length > 2;
  const shownRuns = new Set(open.run ? runs : runs.slice(0, 3));
  const out: ({ kind: 'item'; x: GroupItem } | { kind: 'done' | 'ghost' | 'run'; n: number; wps: string[] })[] = [];
  for (const x of items) {
    if (x.kind === 'line' && x.mark === 'ok' && foldDone) {
      if (x === lines[0]) out.push({ kind: 'done', n: lines.length, wps: lines.map((y) => y.wp) });
    } else if (x.kind === 'ghost' && foldGhost) {
      if (x === ghosts[0]) out.push({ kind: 'ghost', n: ghosts.length, wps: ghosts.map((y) => y.wp) });
    } else if (x.kind === 'run' && !shownRuns.has(x)) {
      if (x === runs[3]) out.push({ kind: 'run', n: runs.length - 3, wps: [] });
    } else {
      out.push({ kind: 'item', x });
    }
  }
  return out;
}

export function RunGroupView({ group, runs, now, from, renderCard, onOpenRun }: {
  group: RunGroup;
  /** every row of the runs answer (who waits on whom, for the folded graph) */
  runs: SwarmOutRun[];
  now: number;
  /** the Swarm Out panel: the title of the session it came from (the head's hover title) */
  from?: string | null;
  /** today's RunningCard for a live package */
  renderCard: (x: Extract<GroupItem, { kind: 'run' }>) => React.ReactNode;
  /** open a package's big card */
  onOpenRun: (r: SwarmOutRun) => void;
}) {
  const { t } = useTranslation();
  const [storedFold, setFold] = useFolded(group.key);
  const [open, setOpen] = useState({ done: false, ghost: false, run: false });
  const folded = storedFold && !group.you;           // a wait on the person is never folded away
  const fetched = useRunTitle(group.kind === 'run' && !group.plan ? group.id : null);
  const fullTitle = group.plan?.title ?? (group.kind === 'run' ? fetched ?? group.id : group.id);
  const title = displayTitle(fullTitle);
  const sep = t('sessionRuns.wakeSep');
  const line = groupLine(group, sep).map((p) => t(`swarmOut.group.line.${p.key}`, p.values));
  const running = group.items.filter((x) => x.kind === 'run').length;
  const said = folded ? [t('swarmOut.group.runningCount', { count: running }), ...line].filter((_s, i) => i > 0 || running > 0) : line;
  const chain = group.plan ? planDuration(group.plan.longest.seconds) : null;
  const ghosts = group.items.filter((x) => x.kind === 'ghost');
  const waitingOnly = ghosts.every((x) => x.kind === 'ghost' && !x.pkg.dropped && (x.pkg.state === 'waiting' || x.pkg.state === 'upstream_closed'));
  const droppedOnly = ghosts.length > 0 && ghosts.every(isDroppedItem);
  const rangeOf = (wps: string[]) => (wps.length > 3 ? `${wps[0]}–${wps[wps.length - 1]}` : wps.join(sep));
  return (
    <section data-testid="so-group" data-group={group.key} data-you={group.you || undefined} data-folded={folded || undefined}
      aria-label={title}>
      <div className="flex items-baseline gap-2.5 mb-1 min-w-0" data-testid="so-group-head"
        title={from ? t('swarmOut.group.from', { title: from }) : undefined}>
        <h3 className="m-0 text-heading font-semibold truncate min-w-0" title={fullTitle}>
          {group.kind === 'run' && <span className={`text-small font-medium mr-1 ${muted}`}>{t('swarmOut.group.kindRun')}</span>}
          {title}
          {from && <span className="sr-only"> · {t('swarmOut.group.from', { title: from })}</span>}
        </h3>
        <span className={`text-small whitespace-nowrap tabular-nums ${muted}`} data-testid="so-group-progress">
          <b className="font-semibold text-[var(--color-text-secondary)]">{t('swarmOut.group.progress', { done: group.done, total: group.total })}</b>
          {group.dropped > 0 && <span data-testid="so-group-dropped"> · {t('swarmOut.group.droppedCount', { count: group.dropped })}</span>}
          {chain && <> · {chain}</>}
        </span>
        {!group.you && (
          <button type="button" className={`text-small ${dim} hover:text-[var(--color-text-muted)]`} data-testid="so-group-fold"
            aria-expanded={!folded} onClick={() => setFold(!folded)}>{t(folded ? 'swarmOut.group.unfold' : 'swarmOut.group.fold')}</button>
        )}
      </div>
      {said.length > 0 && (
        <div className="mb-2.5 text-body text-[var(--color-text-secondary)]" data-testid="so-group-line-says">{said.join(' · ')}</div>
      )}
      {folded ? (group.plan && (
        <div className="mt-1.5" data-testid="so-group-layers">
          <ErrorBoundary fallback={null}><Suspense fallback={null}><PlanGraph plan={group.plan} runs={runs} label={title} onPick={(p) => {
            const r = p.dispatch_id ? runs.find((x) => x.dispatch_id === p.dispatch_id) : undefined;
            if (r) onOpenRun(r);
          }} /></Suspense></ErrorBoundary>
        </div>
      )) : (
        <ul className="so-rail" role="list" data-testid="so-group-rail">
          {railOf(group.items, open).map((e, i) => (
            <li key={e.kind === 'item' ? `${e.x.kind}:${e.x.wp}${e.x.kind === 'run' ? `:${e.x.run.dispatch_id}` : ''}` : `fold:${e.kind}:${i}`}>
              {e.kind === 'item' ? (
                e.x.kind === 'run' ? renderCard(e.x)
                  : e.x.kind === 'line' ? <Line x={e.x} now={now} onOpen={onOpenRun} />
                    : <Ghost x={e.x} />
              ) : e.kind === 'done' ? (
                <More testId="so-group-more-done" onClick={() => setOpen((o) => ({ ...o, done: true }))}
                  text={t('swarmOut.group.doneFolded', { count: e.n, wps: e.wps.slice(0, 3).join(sep) + (e.wps.length > 3 ? '…' : '') })} />
              ) : e.kind === 'ghost' ? (
                <More testId="so-group-more-ghost" onClick={() => setOpen((o) => ({ ...o, ghost: true }))}
                  text={t(droppedOnly ? 'swarmOut.group.droppedFolded' : waitingOnly ? 'swarmOut.group.unsentFolded' : 'swarmOut.group.unsentFoldedMixed', { count: e.n, wps: rangeOf(e.wps) })} />
              ) : (
                <More testId="so-group-more-run" onClick={() => setOpen((o) => ({ ...o, run: true }))}
                  text={t('swarmOut.group.moreRunning', { count: e.n })} />
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** The plans with no live run and packages never sent (runGroups ``unsent``): one muted
 *  line under Running, "N plans have packages never sent; their dispatching agent handles
 *  them", that opens in place to one line per plan: its title, which packages, since when.
 *  Nothing here is amber: the person has nothing to do with it. Open or not is kept for
 *  this view only. */
export function UnsentPlans({ plans, now }: { plans: UnsentPlan[]; now: number }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  if (plans.length === 0) return null;
  const sep = t('sessionRuns.wakeSep');
  return (
    <div className="mt-3" data-testid="so-unsent" data-open={open || undefined}>
      <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)}
        className={`w-full flex items-center gap-2 px-2.5 py-1.5 -mx-2.5 rounded-lg text-left text-body min-w-0 cursor-pointer hover:bg-[var(--color-hover)] ${muted}`}
        data-testid="so-unsent-toggle">
        <span aria-hidden className={`w-2.5 flex-none ${dim}`}>◇</span>
        {/* "never sent" while every plan has a package never sent; neutral when one only
            has a package sent whose run is not on this board */}
        <span className="min-w-0">{t(plans.every((u) => u.wps.length > 0) ? 'swarmOut.board.unsent' : 'swarmOut.board.unsentOpen', { count: plans.length })}</span>
        <span aria-hidden className={`ml-auto pl-2 flex-none ${dim}`}>{open ? '▾' : '▸'}</span>
      </button>
      {open && (
        <div className="pl-5 pb-1" data-testid="so-unsent-lines">
          {plans.map((u) => (
            <div key={u.key} className={`flex items-center gap-2 py-1 text-body min-w-0 ${muted}`} data-testid="so-unsent-line" data-plan={u.plan.plan}>
              <span className="truncate text-[var(--color-text-secondary)]" title={u.plan.title}>{displayTitle(u.plan.title)}</span>
              <span className={`ml-auto pl-2 whitespace-nowrap tabular-nums ${dim}`}>
                {[u.wps.length ? t('swarmOut.board.unsentWps', { wps: u.wps.join(sep) }) : null,
                  u.out.length ? t('swarmOut.board.unsentOut', { wps: u.out.join(sep) }) : null,
                  u.since > 0 ? t('swarmOut.board.unsentSince', { since: clock(new Date(u.since).toISOString(), now) }) : null].filter(Boolean).join(' · ')}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
