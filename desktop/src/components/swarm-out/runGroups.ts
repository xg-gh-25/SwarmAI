/**
 * Runs grouped by plan (design docs/design/2026-11-30-runs-grouped-by-plan.md §4.3): what
 * the run board draws, as pieces of work. Pure: no React, no request.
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
 * - A group goes under Running when one of its runs is live or its plan is open; a group
 *   with neither a live run nor a document has its runs listed in Recently done as before
 *   (the group is not drawn, so none is hidden).
 * - Recently done (``done``) is one list of pieces of work, the latest to end first
 *   (``endOf``: a run's end on its Hive, else its settle, else its start; a plan's, the
 *   latest of its runs', else of its packages' done times, else when it was written): a
 *   loose run is its done row; a done plan of one package is that run's done row (a line
 *   with its end when the row is not on the board); a done plan of two packages or more
 *   is one row that opens in place to its packages' lines (the group's ``line`` items).
 * - Order: a piece with a run that waits on the person first (in the board's own order of
 *   those runs), then the piece that changed last. Counting is in pieces: a group or a
 *   loose run is one, a piece that waits on the person counted once.
 * - The walk (J / K on the big card) is the live runs in the order the board shows them.
 *
 * @exports groupKey, stripWp, boardPieces, groupLine, compareWp, endOf, and their types
 */
import type { DispatchPlanAttempt, DispatchPlanPackage, DispatchPlanView, SwarmOutAsk, SwarmOutRun } from '../../services/swarmOut';
import { waitingSince } from './runReview';
import { outcomeOf } from './historyStats';
import { isDroppedPkg } from './stage';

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
  | { kind: 'loose'; key: string; run: SwarmOutRun; you: boolean };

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
  /** under Running, in the board's order */
  running: Piece[];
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
   *  wait on the person, a live run and every live run answered for by its session), the
   *  other ones with a live run (a group with none, its packages not sent yet, is neither) */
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

function buildGroup(key: string, rows: SwarmOutRun[], plan: DispatchPlanView | null, liveIds: Set<string>,
  you: Set<string>, all: SwarmOutRun[], asks: SwarmOutAsk[]): RunGroup {
  const [kind, id] = key.startsWith('plan:') ? ['plan' as const, key.slice(5)] : ['run' as const, key.slice(4)];
  // each package's latest run (its earlier ones are attempts, on the big card)
  const latest = new Map<string, SwarmOutRun>();
  for (const r of [...rows].sort(latestFirst)) {
    const wp = r.wp || r.dispatch_id;
    if (!latest.has(wp)) latest.set(wp, r);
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
    if (run && liveIds.has(run.dispatch_id)) {
      const tries = pkg?.attempts?.map((a) => a.dispatch_id)
        ?? all.filter((r) => groupKey(r) === key && (r.wp || r.dispatch_id) === wp).sort((a, b) => -latestFirst(a, b)).map((r) => r.dispatch_id);
      const at = tries.indexOf(run.dispatch_id);
      items.push({ kind: 'run', wp, run, pkg, attempt: at >= 0 ? at + 1 : Math.max(1, tries.length), you: you.has(run.dispatch_id) });
    } else if (run) {
      items.push({ kind: 'line', wp, title, mark: outcomeOf(run) === 'ok' ? 'ok' : 'off', run, pkg });
    } else if (pkg && !pkg.sent) {
      items.push({ kind: 'ghost', wp, title: pkg.title, pkg });
    } else if (pkg) {
      const row = pkg.dispatch_id ? byId.get(pkg.dispatch_id) ?? null : null;
      items.push({ kind: 'line', wp, title: pkg.title, mark: pkg.state === 'done' ? 'ok' : pkg.state === 'closed' ? 'off' : 'open', run: row, pkg });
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
export function boardPieces({ live, recent, you, all, plans, asks = [] }: {
  live: SwarmOutRun[]; recent: SwarmOutRun[]; you: Set<string>; all: SwarmOutRun[];
  plans: DispatchPlanView[] | null; asks?: SwarmOutAsk[];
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
  for (const k of keys) {
    const rows = rowsOf.get(k) ?? [];
    const doc = docs.get(k) ?? null;
    const hasLive = rows.some((r) => liveIds.has(r.dispatch_id));
    if (hasLive || (doc && !doc.done)) groups.push(buildGroup(k, rows, doc, liveIds, you, all, asks));
    else if (doc) done.push(donePlan(k, rows, doc, liveIds, you, all, asks));
    else done.push(...rows.map(loneRow));     // not drawn as a group: listed as before
  }
  done.sort((a, b) => (b.endAt - a.endAt) || a.key.localeCompare(b.key));
  // pieces under Running: the groups and the loose live runs
  const pieces: Piece[] = [
    ...groups.map((g) => ({ kind: 'group' as const, key: g.key, group: g })),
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
  // a piece "runs" while it has a live run; a group with none (packages not sent yet) is
  // under Running but neither followed nor running
  const liveRuns = (p: Piece) => (p.kind === 'loose' ? [p.run]
    : p.group.items.flatMap((x) => (x.kind === 'run' ? [x.run] : [])));
  const isYou = (p: Piece) => (p.kind === 'loose' ? p.you : p.group.you);
  const runningPieces = running.filter((p) => !isYou(p) && liveRuns(p).length > 0);
  const youN = running.filter(isYou).length;
  const follows = runningPieces.filter((p) => liveRuns(p).every((r) => r.needs_person === false)).length;
  return {
    running, done, recent: done.flatMap((p) => (p.kind === 'run' ? [p.run] : [])), walk, places, attempts,
    counts: { running: running.length, you: youN, follows, others: runningPieces.length - follows, recent: done.length },
  };
}

/** A done plan as one piece of Recently done (see the header): its packages' lines from
 *  the group built as for Running (each package's latest run), its end the latest of its
 *  runs' ends, else of its packages' done times, else when the plan was last written. */
function donePlan(key: string, rows: SwarmOutRun[], doc: DispatchPlanView, liveIds: Set<string>, you: Set<string>,
  all: SwarmOutRun[], asks: SwarmOutAsk[]): DonePiece {
  const g = buildGroup(key, rows, doc, liveIds, you, all, asks);
  const lines = g.items.filter((x): x is LineItem => x.kind === 'line');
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
 *  package not sent. */
export function isDroppedItem(x: GroupItem): boolean {
  if (x.kind === 'ghost') return isDroppedPkg(x.pkg);
  return x.kind === 'line' && x.mark === 'off' && isDroppedPkg(x.pkg, x.run);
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
