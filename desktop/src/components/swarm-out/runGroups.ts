/**
 * Runs grouped by plan (design docs/design/2026-11-30-runs-grouped-by-plan.md §4.3; the calm
 * redesign of the run view): what the run board draws, as pieces of work. Pure: no React,
 * no request.
 *
 * - A run's group is the id written when it was dispatched: its ``plan`` (a session plan)
 *   or its ``parent_run`` (a Swarm Run); a run with neither is a piece of its own. Never
 *   its title, its session or its time. A plan is the piece of work: the dispatching agent
 *   adds each next wave to it (``swarm_out dispatch-many --plan``), so one group gathers
 *   every wave's runs, and a done plan given new packages is open again.
 * - Groups are built from the run rows. The plan document (GET /plans) only adds what the
 *   rows do not have: the dependencies, the packages not sent, the plan's title, progress
 *   and longest chain. A plan not read, unreadable or another session's leaves its runs in
 *   a group built from them alone: no run disappears because it belongs to a plan.
 * - A package shows its latest run only; earlier attempts are listed on the big card.
 * - Running holds only pieces with a live run (one that runs, or waits on the agent or on
 *   the person; a package with live attempts shows each of them, never only a newer one
 *   that ended). A group
 *   without one is never under Running, whether or not its owner finished its plan
 *   (``plan finish``):
 *   - when its plan is not finished and still has a package that can be sent (ready,
 *     waiting) or one sent whose run is not on this board, it is one entry of ``unsent``:
 *     the board folds all of them into one muted line; its runs that ended are rows of
 *     Recently done;
 *   - otherwise every package went out and ended, or never will (its upstream closed, or
 *     the plan was finished without it): the plan is done and goes to Recently done (its
 *     closed and never-sent packages are its discarded lines); a group with no document
 *     has its runs listed in Recently done one by one (the group is not drawn, so none
 *     is hidden).
 * - A plan of exactly one package is never drawn as a group: under Running it is that
 *   run's card (a ``loose`` piece that keeps its package id and attempt); in Recently done
 *   that run's row.
 * - Recently done (``done``) is one list of pieces of work, the latest to end first
 *   (``endOf``: a run's end on its Hive, else its settle, else its start; a plan's, the
 *   latest of its runs', else of its packages' done times, else when it was written): a
 *   loose run is its done row; a done plan of one package is that run's done row (a line
 *   with its end when the row is not on the board); a done plan of two packages or more
 *   is one row that opens in place to its packages' lines (the group's ``line`` items).
 *   Given ``now``, a done plan none of whose runs is on the board is kept only when it
 *   ended in the last 72 hours (runReview.RECENT_MS), like the runs.
 *   ``doneDays`` groups that list by the local calendar day each piece ended: per day its
 *   counts, the discarded pieces one row each and the accepted ones (folded by the board);
 *   within a day and an outcome, pieces with the same shown title (a package sent again)
 *   are one row with their count, the latest one's.
 * - Order: a piece with a run that waits on the person first (in the board's own order of
 *   those runs), then the piece that changed last. Counting is in pieces: a group or a
 *   loose run is one, a piece that waits on the person counted once. The section's count,
 *   the verdict and ``counts`` all count the pieces under Running, so none can disagree.
 * - The walk (J / K on the big card) is the live runs in the order the board shows them.
 *
 * @exports groupKey, stripWp, shownTitle, boardPieces, doneDays, doneOutcome, groupLine, isDroppedItem, compareWp, endOf, and their types
 */
import type { DispatchPlanAttempt, DispatchPlanPackage, DispatchPlanView, SwarmOutAsk, SwarmOutRun } from '../../services/swarmOut';
import { RECENT_MS, waitingSince } from './runReview';
import { outcomeOf } from './historyStats';
import { isDiscarded, isDroppedPkg } from './stage';
import { displayTitle } from './title';

/** The group a run belongs to (``plan:<id>`` / ``run:<id>``), or null for a loose run. */
export function groupKey(r: Pick<SwarmOutRun, 'plan' | 'parent_run'>): string | null {
  if (r.plan) return `plan:${r.plan}`;
  if (r.parent_run) return `run:${r.parent_run}`;
  return null;
}

/** "W1 · parser" -> "parser": the package id is shown from ``wp``, not twice. */
export function stripWp(title: string, wp: string | null | undefined): string {
  if (!wp) return title;
  const head = `${wp} · `;
  return title.startsWith(head) ? title.slice(head.length) : title;
}

/** A package's title as the board shows it: without a tracker id (./title) and without
 *  its package id in front, in whichever order the two were written. */
export function shownTitle(title: string, wp?: string | null): string {
  return displayTitle(stripWp(displayTitle(title), wp));
}

/** W2 before W10: package ids by their letters, then their number. */
export function compareWp(a: string, b: string): number {
  return a.localeCompare(b, undefined, { numeric: true, sensitivity: 'base' });
}

/** One entry of a group's rail. */
export type GroupItem =
  /** a live package: today's RunningCard */
  | { kind: 'run'; wp: string; run: SwarmOutRun; pkg: DispatchPlanPackage | null; attempt: number; you: boolean }
  /** a package that went out and is not live: done (``ok``), closed (``off``), or sent with
   *  no row on this board (``open``); ``run`` when its row can open the big card */
  | { kind: 'line'; wp: string; title: string; mark: 'ok' | 'off' | 'open'; run: SwarmOutRun | null; pkg: DispatchPlanPackage | null }
  /** a package not sent yet (from the plan document only) */
  | { kind: 'ghost'; wp: string; title: string; pkg: DispatchPlanPackage };

export interface RunGroup {
  key: string;
  kind: 'plan' | 'run';
  /** the plan's or the lead run's id */
  id: string;
  /** the plan document, when it was read */
  plan: DispatchPlanView | null;
  items: GroupItem[];
  /** one of its runs waits on the person */
  you: boolean;
  /** packages done, of its packages not dropped (a dropped one has ended: counted apart) */
  done: number;
  total: number;
  dropped: number;
  /** when it last changed (ms) */
  changedAt: number;
}

export type Piece =
  | { kind: 'group'; key: string; group: RunGroup }
  /** a run of no group, or the one package of a one-package plan (``wp``, ``attempt``) */
  | { kind: 'loose'; key: string; run: SwarmOutRun; you: boolean; wp?: string; attempt?: number };

/** A plan with no live run that is not finished: one line of the board's folded "never
 *  sent" line. ``wps``: its packages that can still be sent (ready, waiting), in dependency
 *  order; ``out``: its packages sent whose run is not on this board (still out, as far as
 *  the plan knows); ``since``: when the plan was last written (ms, 0 when unknown). */
export interface UnsentPlan { key: string; plan: DispatchPlanView; wps: string[]; out: string[]; since: number }

export type LineItem = Extract<GroupItem, { kind: 'line' }>;

/** One piece of work in Recently done (see the header); ``endAt``: when it ended (ms). */
export type DonePiece =
  /** a loose run, or the one run of a done plan of one package: its done row */
  | { kind: 'run'; key: string; run: SwarmOutRun; plan: DispatchPlanView | null; endAt: number }
  /** a done plan of one package whose run's row is not on the board: one line */
  | { kind: 'line'; key: string; plan: DispatchPlanView; item: LineItem; endAt: number }
  /** a done plan of two packages or more: one row, open in place to its packages' lines */
  | { kind: 'plan'; key: string; plan: DispatchPlanView; lines: LineItem[]; endAt: number };

export interface BoardPieces {
  /** under Running (pieces with a live run), in the board's order */
  running: Piece[];
  /** plans with no live run and packages never sent (the folded line) */
  unsent: UnsentPlan[];
  /** Recently done: pieces of work, the latest to end first */
  done: DonePiece[];
  /** the runs Recently done shows as done rows, in its order (what their big card walks) */
  recent: SwarmOutRun[];
  /** the live runs in the order shown: what J / K walks */
  walk: string[];
  /** a package's run -> where it is: its plan's title and its package id */
  places: Map<string, { plan: string; wp: string }>;
  /** a package's run -> every attempt of its package (from the plan document) */
  attempts: Map<string, DispatchPlanAttempt[]>;
  /** pieces of work: under Running, of them waiting on the person, followed by Swarm (no
   *  wait on the person, every live run answered for by its session), the other ones;
   *  ``recent``: the pieces of Recently done */
  counts: { running: number; you: number; follows: number; others: number; recent: number };
}

const ms = (iso: string | null | undefined): number => {
  const t = iso ? Date.parse(iso) : NaN;
  return Number.isNaN(t) ? 0 : t;
};

function latestFirst(a: SwarmOutRun, b: SwarmOutRun): number {
  return ms(b.sent_at) - ms(a.sent_at);
}

/** When a run that is done ended (ms): its end on its Hive, else when its session's end
 *  was recorded, else when it settled, else when it was sent. */
export function endOf(r: SwarmOutRun): number {
  return ms(r.result?.ended_at ?? r.end?.at ?? r.settle?.settled?.at ?? r.sent_at);
}

/** The packages of a plan in dependency order: layer, then package id. */
function inLayers(plan: DispatchPlanView): DispatchPlanPackage[] {
  return [...plan.packages].sort((a, b) => (a.layer - b.layer) || compareWp(a.wp, b.wp));
}

/** A group from its runs and its plan document (what the board and a plan card draw). */
export function groupOf(key: string, rows: SwarmOutRun[], plan: DispatchPlanView | null, liveIds: Set<string>,
  you: Set<string>, all: SwarmOutRun[], asks: SwarmOutAsk[]): RunGroup {
  const [kind, id] = key.startsWith('plan:') ? ['plan' as const, key.slice(5)] : ['run' as const, key.slice(4)];
  // each package's latest run (its earlier ones are attempts, on the big card); a package
  // with live attempts shows every live one instead (the newest first), so nothing live is
  // hidden behind a newer attempt that ended, or behind another live one
  const latest = new Map<string, SwarmOutRun>();
  const liveOf = new Map<string, SwarmOutRun[]>();
  for (const r of [...rows].sort(latestFirst)) {
    const wp = r.wp || r.dispatch_id;
    if (!latest.has(wp)) latest.set(wp, r);
    if (liveIds.has(r.dispatch_id)) liveOf.set(wp, [...(liveOf.get(wp) ?? []), r]);
  }
  const pkgs = new Map((plan?.packages ?? []).map((p) => [p.wp, p]));
  const order = [...(plan ? inLayers(plan).map((p) => p.wp) : []),
    ...[...latest.keys()].filter((w) => !pkgs.has(w)).sort(compareWp)];
  const byId = new Map(all.map((r) => [r.dispatch_id, r]));
  const items: GroupItem[] = [];
  for (const wp of order) {
    const pkg = pkgs.get(wp) ?? null;
    const run = latest.get(wp) ?? null;
    const title = run ? stripWp(run.title, wp) : pkg?.title ?? wp;
    const lives = liveOf.get(wp) ?? [];
    if (lives.length) {
      const tries = pkg?.attempts?.map((a) => a.dispatch_id)
        ?? all.filter((r) => groupKey(r) === key && (r.wp || r.dispatch_id) === wp).sort((a, b) => -latestFirst(a, b)).map((r) => r.dispatch_id);
      for (const r of lives) {
        const at = tries.indexOf(r.dispatch_id);
        items.push({ kind: 'run', wp, run: r, pkg, attempt: at >= 0 ? at + 1 : Math.max(1, tries.length), you: you.has(r.dispatch_id) });
      }
    } else if (run) {
      items.push({ kind: 'line', wp, title, mark: outcomeOf(run) === 'ok' ? 'ok' : 'off', run, pkg });
    } else if (pkg && !pkg.sent) {
      items.push({ kind: 'ghost', wp, title: pkg.title, pkg });
    } else if (pkg) {
      // sent, and its run is not among this group's rows: its row, when the answer has it
      // (older than the window, or shown under another piece), says how it ended; the
      // package's own state stays "sent" for a run that stopped
      const row = pkg.dispatch_id ? byId.get(pkg.dispatch_id) ?? null : null;
      const mark = pkg.state === 'done' ? 'ok' : pkg.state === 'closed' ? 'off'
        : row && !liveIds.has(row.dispatch_id) ? (outcomeOf(row) === 'ok' ? 'ok' : 'off') : 'open';
      items.push({ kind: 'line', wp, title: pkg.title, mark, run: row, pkg });
    }
  }
  // the run that waits on the person first; the rest keep the dependency order
  const sorted = [...items.filter((x) => x.kind === 'run' && x.you), ...items.filter((x) => !(x.kind === 'run' && x.you))];
  const done = items.filter((x) => x.kind === 'line' && x.mark === 'ok').length;
  const dropped = items.filter(isDroppedItem).length;
  const changed = Math.max(0, ms(plan?.updated_at), ...rows.map((r) => Math.max(ms(r.sent_at), ms(waitingSince(r, asks)))));
  return { key, kind, id, plan, items: sorted, you: sorted.some((x) => x.kind === 'run' && x.you), done, total: items.length - dropped, dropped, changedAt: changed };
}

/** What the board draws (see the header). *live*, *recent* and *you*: the board's own
 *  split (runReview.boardParts); *all*: every row of the answer (a done package's row
 *  that left Recently done still opens its big card); *plans*: the plan documents of
 *  this scope, null when not read. */
export function boardPieces({ live, recent, you, all, plans, asks = [], now }: {
  live: SwarmOutRun[]; recent: SwarmOutRun[]; you: Set<string>; all: SwarmOutRun[];
  plans: DispatchPlanView[] | null; asks?: SwarmOutAsk[];
  /** keeps Recently done's plans to the last 72 hours (see the header); absent: all */
  now?: number;
}): BoardPieces {
  const liveIds = new Set(live.map((r) => r.dispatch_id));
  const docs = new Map((plans ?? []).map((p) => [`${p.kind === 'run' ? 'run' : 'plan'}:${p.plan}`, p]));
  const rowsOf = new Map<string, SwarmOutRun[]>();
  for (const r of [...live, ...recent]) {
    const k = groupKey(r);
    if (k) rowsOf.set(k, [...(rowsOf.get(k) ?? []), r]);
  }
  const keys = [...new Set([...rowsOf.keys(), ...docs.keys()])];
  const groups: RunGroup[] = [];
  const done: DonePiece[] = [];
  const loneRow = (r: SwarmOutRun): DonePiece => ({ kind: 'run', key: r.dispatch_id, run: r, plan: null, endAt: endOf(r) });
  done.push(...recent.filter((r) => !groupKey(r)).map(loneRow));
  const unsent: UnsentPlan[] = [];
  const recentIds = new Set(recent.map((r) => r.dispatch_id));
  for (const k of keys) {
    const rows = rowsOf.get(k) ?? [];
    const doc = docs.get(k) ?? null;
    const g = groupOf(k, rows, doc, liveIds, you, all, asks);
    // live: one of its shown packages is a live run (groupOf shows a live attempt first)
    if (g.items.some((x) => x.kind === 'run')) { groups.push(g); continue; }
    if (!doc) { done.push(...rows.map(loneRow)); continue; }    // not drawn as a group: listed as before
    // one of its packages' runs is live under another piece (its row names another group):
    // shown there; the plan is neither unsent nor done, its ended runs rows of their own
    if (g.items.some((x) => x.kind === 'line' && x.run && liveIds.has(x.run.dispatch_id))) { done.push(...rows.map(loneRow)); continue; }
    // not finished: a package that can still be sent, or one sent whose run is not here; a
    // package whose upstream closed will never be sent, and a finished plan sends nothing
    const canSend = doc.done ? [] : g.items.filter((x) => x.kind === 'ghost' && x.pkg.state !== 'upstream_closed');
    const out = doc.done ? [] : g.items.filter((x) => x.kind === 'line' && x.mark === 'open');
    if (canSend.length || out.length) {
      unsent.push({ key: k, plan: doc, wps: canSend.map((x) => x.wp), out: out.map((x) => x.wp), since: ms(doc.updated_at) });
      // its runs that ended stay in Recently done, one row each
      done.push(...rows.map(loneRow));
      continue;
    }
    const piece = donePlan(g, rows, doc);
    // a plan none of whose runs is in the window: kept while it ended in the window (one
    // with no known end is not claimed as recent)
    if (now == null || rows.some((r) => recentIds.has(r.dispatch_id)) || (piece.endAt > 0 && now - piece.endAt < RECENT_MS)) done.push(piece);
  }
  done.sort((a, b) => (b.endAt - a.endAt) || a.key.localeCompare(b.key));
  unsent.sort((a, b) => (b.since - a.since) || a.key.localeCompare(b.key));
  // pieces under Running: the groups (a one-package one as its run's card) and the loose
  // live runs
  const asPiece = (g: RunGroup): Piece => {
    const [only] = g.items;
    return g.items.length === 1 && only.kind === 'run'
      ? { kind: 'loose', key: g.key, run: only.run, you: only.you, wp: only.run.wp ?? undefined, attempt: only.attempt }
      : { kind: 'group', key: g.key, group: g };
  };
  const pieces: Piece[] = [
    ...groups.map(asPiece),
    ...live.filter((r) => !groupKey(r)).map((r) => ({ kind: 'loose' as const, key: r.dispatch_id, run: r, you: you.has(r.dispatch_id) })),
  ];
  const liveOrder = new Map(live.map((r, i) => [r.dispatch_id, i]));
  const youAt = (p: Piece): number => {
    const ids = p.kind === 'loose' ? (p.you ? [p.run.dispatch_id] : [])
      : p.group.items.filter((x) => x.kind === 'run' && x.you).map((x) => (x as { run: SwarmOutRun }).run.dispatch_id);
    return ids.length ? Math.min(...ids.map((i) => liveOrder.get(i) ?? Infinity)) : Infinity;
  };
  const changed = (p: Piece) => (p.kind === 'group' ? p.group.changedAt
    : Math.max(ms(p.run.sent_at), ms(waitingSince(p.run, asks))));
  const running = pieces.map((p, i) => ({ p, i, y: youAt(p), c: changed(p) }))
    .sort((a, b) => (a.y - b.y) || (a.y === Infinity ? (b.c - a.c) : 0) || (a.i - b.i))
    .map((x) => x.p);
  const walk: string[] = [];
  const places = new Map<string, { plan: string; wp: string }>();
  const attempts = new Map<string, DispatchPlanAttempt[]>();
  for (const p of running) {
    if (p.kind === 'loose') { walk.push(p.run.dispatch_id); continue; }
    for (const x of p.group.items) {
      if (x.kind === 'run') walk.push(x.run.dispatch_id);
    }
  }
  for (const g of groups) {
    const name = g.plan?.title ?? g.id;
    for (const x of g.items) {
      const r = x.kind === 'ghost' ? null : x.run;
      if (!r) continue;
      places.set(r.dispatch_id, { plan: name, wp: x.wp });
      if (x.pkg?.attempts) attempts.set(r.dispatch_id, x.pkg.attempts);
    }
  }
  // every piece under Running has a live run: it waits on the person, or Swarm follows it
  // (every live run answered for by its session), or it is one of the others
  const liveRuns = (p: Piece) => (p.kind === 'loose' ? [p.run]
    : p.group.items.flatMap((x) => (x.kind === 'run' ? [x.run] : [])));
  const isYou = (p: Piece) => (p.kind === 'loose' ? p.you : p.group.you);
  const runningPieces = running.filter((p) => !isYou(p));
  const youN = running.length - runningPieces.length;
  const follows = runningPieces.filter((p) => liveRuns(p).every((r) => r.needs_person === false)).length;
  return {
    running, unsent, done, recent: done.flatMap((p) => (p.kind === 'run' ? [p.run] : [])), walk, places, attempts,
    counts: { running: running.length, you: youN, follows, others: runningPieces.length - follows, recent: done.length },
  };
}

/** A done plan as one piece of Recently done (see the header): its packages' lines from
 *  the group built as for Running (each package's latest run; a package never sent, its
 *  upstream closed or the plan finished without it, a discarded line), its end the latest
 *  of its runs' ends, else of its packages' done times, else when the plan was last
 *  written. */
function donePlan(g: RunGroup, rows: SwarmOutRun[], doc: DispatchPlanView): DonePiece {
  const key = g.key;
  const lines = g.items.flatMap((x): LineItem[] => (x.kind === 'line' ? [x]
    : x.kind === 'ghost' ? [{ kind: 'line', wp: x.wp, title: x.title, mark: 'off', run: null, pkg: x.pkg }] : []));
  const ends = rows.map(endOf).filter((t) => t > 0);
  const endAt = ends.length ? Math.max(...ends)
    : Math.max(0, ...doc.packages.map((p) => ms(p.done_at))) || ms(doc.updated_at);
  if (doc.packages.length === 1 && lines.length === 1) {
    const [x] = lines;
    if (x.run && rows.includes(x.run)) return { kind: 'run', key, run: x.run, plan: doc, endAt };
    return { kind: 'line', key, plan: doc, item: x, endAt };
  }
  return { kind: 'plan', key, plan: doc, lines, endAt };
}

/** A rail entry that has ended on purpose (stage.isDroppedPkg): a closed line, or a
 *  package not sent. A line with no plan package (a group whose plan document is gone)
 *  has only its row to say it: discarded. The one test the rail's words, its count and
 *  the group line read. */
export function isDroppedItem(x: GroupItem): boolean {
  if (x.kind === 'ghost') return isDroppedPkg(x.pkg);
  if (x.kind !== 'line' || x.mark !== 'off') return false;
  return x.pkg ? isDroppedPkg(x.pkg, x.run) : !!x.run && isDiscarded(x.run);
}

/** The pieces of a group's one line: only what its rail does not show (a package closed,
 *  packages ready but not sent, a package whose upstream closed, what the packages not
 *  sent wait for); empty when there is nothing to add. A dropped package (discarded on
 *  purpose, or not sent behind discarded ones) has ended and is never one of them: its
 *  own line or placeholder says why. Each is ``{key, values}`` for
 *  i18n (``swarmOut.group.line.<key>``); *sep* joins package ids. */
export function groupLine(g: RunGroup, sep = ', '): { key: 'closed' | 'ready' | 'upstreamClosed' | 'waits' | 'waitsMany'; values: Record<string, string | number> }[] {
  const out: ReturnType<typeof groupLine> = [];
  const ghosts = g.items.filter((x): x is Extract<GroupItem, { kind: 'ghost' }> => x.kind === 'ghost');
  const saidClosed = new Set(ghosts.flatMap((x) => x.pkg.closed_upstream ?? []));
  for (const x of g.items) {
    if (x.kind === 'line' && x.mark === 'off' && !isDroppedItem(x) && !saidClosed.has(x.wp)) out.push({ key: 'closed', values: { wp: x.wp } });
  }
  const ready = ghosts.filter((x) => x.pkg.state === 'ready').map((x) => x.wp);
  if (ready.length) out.push({ key: 'ready', values: { wps: ready.join(sep) } });
  for (const x of ghosts.filter((y) => y.pkg.state === 'upstream_closed' && !isDroppedItem(y))) {
    out.push({ key: 'upstreamClosed', values: { wp: x.wp, wps: (x.pkg.closed_upstream ?? []).join(sep) } });
  }
  const byUps = new Map<string, string[]>();
  for (const x of ghosts.filter((y) => y.pkg.state === 'waiting')) {
    const ups = (x.pkg.waits_for ?? []).join(sep);
    byUps.set(ups, [...(byUps.get(ups) ?? []), x.wp]);
  }
  for (const [ups, wps] of byUps) {
    out.push(wps.length > 2 ? { key: 'waitsMany', values: { count: wps.length, ups } } : { key: 'waits', values: { wps: wps.join(sep), ups } });
  }
  return out;
}


/** A piece of Recently done is accepted (its result was taken: something of it accepted)
 *  or discarded (nothing taken: closed, reverted, expired, its Hive gone, or stopped). */
export function doneOutcome(p: DonePiece): 'accepted' | 'discarded' {
  if (p.kind === 'run') return outcomeOf(p.run) === 'ok' ? 'accepted' : 'discarded';
  if (p.kind === 'line') return p.item.mark === 'ok' ? 'accepted' : 'discarded';
  return p.lines.some((x) => x.mark === 'ok') ? 'accepted' : 'discarded';
}

/** One row of a day: a piece, or (``count`` > 1) the pieces of the same shown title, the
 *  latest one's (``piece``, ``run``: the run its row opens, null when none is here). */
export interface DoneRowItem { key: string; piece: DonePiece; title: string; count: number; endAt: number; run: SwarmOutRun | null }

/** One local calendar day of Recently done (see the header). ``day``: its local midnight
 *  (ms); ``n`` / ``accepted`` / ``discarded``: its pieces, before same-title rows merge. */
export interface DoneDay { day: number; n: number; accepted: number; discarded: number; off: DoneRowItem[]; ok: DoneRowItem[] }

const localDay = (t: number): number => { const d = new Date(t); d.setHours(0, 0, 0, 0); return d.getTime(); };

/** The title a piece's row shows (./title, without the package id). */
export function donePieceTitle(p: DonePiece): string {
  if (p.kind === 'run') return shownTitle(p.run.title, p.run.wp);
  if (p.kind === 'line') return shownTitle(p.item.title, p.item.wp);
  return displayTitle(p.plan.title);
}

/** Recently done by the local day each piece ended, the newest day first (see the
 *  header). *done*: boardPieces' ``done``, the latest first; a piece with no known end is
 *  on the day of *now*. A done plan of two packages or more is never merged. */
export function doneDays(done: DonePiece[], now: number): DoneDay[] {
  const days = new Map<number, DoneDay>();
  const merged = new Map<string, DoneRowItem>();
  for (const p of done) {
    const end = p.endAt > 0 ? p.endAt : now;
    const day = localDay(end);
    let d = days.get(day);
    if (!d) { d = { day, n: 0, accepted: 0, discarded: 0, off: [], ok: [] }; days.set(day, d); }
    const outcome = doneOutcome(p);
    d.n += 1;
    if (outcome === 'accepted') d.accepted += 1; else d.discarded += 1;
    const title = donePieceTitle(p);
    const list = outcome === 'accepted' ? d.ok : d.off;
    const same = `${day}|${outcome}|${title}`;
    const seen = p.kind === 'plan' ? undefined : merged.get(same);
    if (seen) { seen.count += 1; continue; }                // the list is the latest first
    const run = p.kind === 'run' ? p.run : p.kind === 'line' ? p.item.run : null;
    const row: DoneRowItem = { key: p.key, piece: p, title, count: 1, endAt: end, run };
    list.push(row);
    if (p.kind !== 'plan') merged.set(same, row);
  }
  return [...days.values()].sort((a, b) => b.day - a.day);
}
