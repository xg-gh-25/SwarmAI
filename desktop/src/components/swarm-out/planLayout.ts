/**
 * planLayout — where each package of a dispatch plan stands in its drawn graph (design
 * docs/design/2026-11-30-plan-dag-in-chat.md §4.4; the mock's ``planLayout`` is this
 * algorithm). Pure: no React, no DOM, so it is tested on its own (planLayout.test.ts).
 *
 *  1. Packages with at least one edge (an ``after``, or another package waiting for it)
 *     form the graph; the ones nothing connects form a grid band under it, at most five
 *     a row, so the many independent packages of a ``dispatch-many`` never crowd one row.
 *  2. A row is the backend's layer (core/dispatch_plan.layers), layer 0 on top, as the
 *     CLI's text graph has it. Nothing here recomputes a dependency.
 *  3. An edge that skips rows passes a 14px slot in each row between, straight down
 *     through its middle, so it never crosses a node.
 *  4. Order within a row: the plan's order, then four barycenter sweeps (down by the
 *     upstream's mean place, up by the downstream's), ties kept in the plan's order. The
 *     same input always gives the same picture.
 *  5. One node width for the whole graph, set by its widest row:
 *     ``clamp((width - slots - gaps) / nodes, 64, 196)``; from 100px a node has two lines
 *     (dot, id and title; state and time), below it only the dot, the id and a state
 *     glyph (``compact``).
 *  6. No wrapping, ever (a wrapped row would put edges through nodes): when 64px is still
 *     too wide the graph is wider than the space and scrolls.
 *  7. Edges are cubic curves from an upstream's bottom to a downstream's top; several
 *     edges into or out of one node spread along its side, by the other end's place.
 *  8. ``hidden``: packages left out of the graph (the leading layers a long chain folds,
 *     decided once by the caller: ``foldedLayers``); their rows and edges are not drawn,
 *     and a package keeps its place in the graph (never moves to the band) when only
 *     hidden packages connected it.
 */

export const GAP = 12;
export const FREE_GAP = 10;
export const ROW_GAP = 26;
export const SLOT = 14;
export const MIN_W = 64;
export const MAX_W = 196;
export const TITLE_FROM = 100;
export const FULL_H = 46;
export const COMPACT_H = 30;
/** a grid band row holds at most this many packages */
export const BAND_MAX = 5;
const BAND_MIN_W = 168;
const BAND_MAX_W = 240;
/** a graph with more rows than this folds its leading rows that are all done */
export const FOLD_ROWS = 6;

export interface LayoutPackage {
  wp: string;
  layer: number;
  after: string[];
}

export interface NodeBox {
  /** the package id; a slot's id is ``<u>><v>#<row>`` */
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
  /** a package (false: a slot an edge passes through) */
  real: boolean;
  /** a package of the grid band */
  free?: boolean;
  /** its row in the graph (the band: -1) */
  row: number;
}

export interface EdgePath {
  u: string;
  v: string;
  d: string;
  /** the slots it passes, one per row it skips */
  via: string[];
}

export interface PlanLayout {
  box: Map<string, NodeBox>;
  paths: EdgePath[];
  width: number;
  height: number;
  compact: boolean;
  /** the packages in reading order: the graph's rows top down, left to right, then the band */
  order: string[];
  /** the band's packages, in the plan's order */
  free: string[];
}

interface Slot { id: string; real: boolean; order: number }

/** Layout of *packages* (in the plan's order) into *width* pixels (see the header). */
export function planLayout(packages: LayoutPackage[], width: number, hidden: ReadonlySet<string> = new Set()): PlanLayout {
  const W = Math.max(MIN_W, Number.isFinite(width) ? width : MIN_W);
  const ids = new Set(packages.map((p) => p.wp));
  const pk = new Map(packages.map((p, i) => [p.wp, { ...p, after: [...new Set(p.after)].filter((a) => ids.has(a) && a !== p.wp), order: i }]));
  const down = new Map<string, string[]>();
  for (const p of pk.values()) for (const a of p.after) down.set(a, [...(down.get(a) ?? []), p.wp]);
  const linked = (wp: string) => (pk.get(wp)?.after.length ?? 0) > 0 || (down.get(wp)?.length ?? 0) > 0;
  const free = packages.filter((p) => !linked(p.wp) && !hidden.has(p.wp)).map((p) => p.wp);
  const conn = [...pk.values()].filter((p) => linked(p.wp) && !hidden.has(p.wp));
  // rows: the backend's layers of the drawn connected packages
  const levels = [...new Set(conn.map((p) => p.layer))].sort((a, b) => a - b);
  const rowOf = new Map(levels.map((l, i) => [l, i]));
  const rows: Slot[][] = levels.map(() => []);
  for (const p of conn) rows[rowOf.get(p.layer) as number].push({ id: p.wp, real: true, order: p.order });
  // edges; one over more than one row passes a slot in each row between
  const edges: { u: string; v: string; via: string[] }[] = [];
  for (const v of conn) {
    for (const u of v.after) {
      if (hidden.has(u)) continue;
      const ru = rowOf.get((pk.get(u) as LayoutPackage).layer);
      const rv = rowOf.get(v.layer);
      if (ru === undefined || rv === undefined || ru >= rv) continue;
      const via: string[] = [];
      for (let r = ru + 1; r < rv; r++) {
        const id = `${u}>${v.wp}#${r}`;
        rows[r].push({ id, real: false, order: v.order + 0.5 });
        via.push(id);
      }
      edges.push({ u, v: v.wp, via });
    }
  }
  // order within a row: the plan's order, then barycenter sweeps (down, up) x4; stable
  const preds = new Map<string, string[]>();
  const succs = new Map<string, string[]>();
  const link = (a: string, b: string) => {
    preds.set(b, [...(preds.get(b) ?? []), a]);
    succs.set(a, [...(succs.get(a) ?? []), b]);
  };
  for (const e of edges) {
    const chain = [e.u, ...e.via, e.v];
    for (let i = 0; i + 1 < chain.length; i++) link(chain[i], chain[i + 1]);
  }
  rows.forEach((r) => r.sort((a, b) => a.order - b.order));
  const pos = new Map<string, number>();
  const index = () => rows.forEach((r) => r.forEach((n, i) => pos.set(n.id, i)));
  index();
  const bary = (n: Slot, nb: Map<string, string[]>) => {
    const xs = (nb.get(n.id) ?? []).map((x) => pos.get(x) as number);
    return xs.length ? xs.reduce((s, x) => s + x, 0) / xs.length : (pos.get(n.id) as number);
  };
  for (let s = 0; s < 4; s++) {
    for (let r = 1; r < rows.length; r++) {
      const b = new Map(rows[r].map((n) => [n.id, bary(n, preds)]));
      rows[r].sort((a, c) => ((b.get(a.id) as number) - (b.get(c.id) as number)) || (a.order - c.order));
      index();
    }
    for (let r = rows.length - 2; r >= 0; r--) {
      const b = new Map(rows[r].map((n) => [n.id, bary(n, succs)]));
      rows[r].sort((a, c) => ((b.get(a.id) as number) - (b.get(c.id) as number)) || (a.order - c.order));
      index();
    }
  }
  // width: the widest row decides one node width for the whole graph
  const reals = (r: Slot[]) => r.filter((n) => n.real).length;
  const need = (r: Slot[], w: number) => reals(r) * w + (r.length - reals(r)) * SLOT + Math.max(0, r.length - 1) * GAP;
  let w = MAX_W;
  for (const r of rows) {
    if (reals(r)) w = Math.min(w, (W - (r.length - reals(r)) * SLOT - (r.length - 1) * GAP) / reals(r));
  }
  w = Math.max(MIN_W, Math.floor(w));
  const compact = w < TITLE_FROM;
  const h = compact ? COMPACT_H : FULL_H;
  const gw = Math.max(W, ...rows.map((r) => need(r, w)));
  const box = new Map<string, NodeBox>();
  rows.forEach((r, ri) => {
    let x = (gw - need(r, w)) / 2;
    for (const n of r) {
      const nw = n.real ? w : SLOT;
      box.set(n.id, { id: n.id, x, y: ri * (h + ROW_GAP), w: nw, h, real: n.real, row: ri });
      x += nw + GAP;
    }
  });
  // ports: several edges into (or out of) one node spread along its side, by the other end's x
  const spread = (id: string, others: string[]) => {
    const b = box.get(id) as NodeBox;
    const m = others.length;
    const step = Math.min(14, (b.w * 0.6) / Math.max(1, m));
    const sorted = [...others].sort((a, c) => (box.get(a) as NodeBox).x - (box.get(c) as NodeBox).x);
    return new Map(sorted.map((o, i) => [o, b.x + b.w / 2 + (i - (m - 1) / 2) * step]));
  };
  const inPort = new Map<string, Map<string, number>>();
  const outPort = new Map<string, Map<string, number>>();
  for (const b of box.values()) {
    if (!b.real) continue;
    inPort.set(b.id, spread(b.id, edges.filter((e) => e.v === b.id).map((e) => (e.via.length ? e.via[e.via.length - 1] : e.u))));
    outPort.set(b.id, spread(b.id, edges.filter((e) => e.u === b.id).map((e) => (e.via.length ? e.via[0] : e.v))));
  }
  const paths: EdgePath[] = edges.map((e) => {
    const hops = [e.u, ...e.via, e.v];
    const a = box.get(e.u) as NodeBox;
    const z = box.get(e.v) as NodeBox;
    const pts: [number, number][] = [[(outPort.get(e.u) as Map<string, number>).get(hops[1]) as number, a.y + a.h]];
    for (const id of e.via) {
      const b = box.get(id) as NodeBox;
      pts.push([b.x + SLOT / 2, b.y], [b.x + SLOT / 2, b.y + b.h]);
    }
    pts.push([(inPort.get(e.v) as Map<string, number>).get(hops[hops.length - 2]) as number, z.y]);
    let d = `M${pts[0][0]},${pts[0][1]}`;
    for (let i = 1; i < pts.length; i++) {
      const [x0, y0] = pts[i - 1];
      const [x1, y1] = pts[i];
      if (x0 === x1) { d += ` L${x1},${y1}`; continue; }
      const k = (y1 - y0) / 2;
      d += ` C${x0},${y0 + k} ${x1},${y1 - k} ${x1},${y1}`;
    }
    return { u: e.u, v: e.v, d, via: e.via };
  });
  // the packages nothing connects: a grid band of their own under the graph
  const gh = rows.length ? rows.length * (h + ROW_GAP) - ROW_GAP : 0;
  const k = Math.max(1, Math.min(free.length, BAND_MAX, Math.floor((W + FREE_GAP) / (BAND_MIN_W + FREE_GAP))));
  const fw = Math.min(BAND_MAX_W, Math.floor((W - (k - 1) * FREE_GAP) / k));
  const top = gh ? gh + ROW_GAP : 0;
  free.forEach((id, i) => {
    box.set(id, { id, x: (i % k) * (fw + FREE_GAP), y: top + Math.floor(i / k) * (FULL_H + FREE_GAP), w: fw, h: FULL_H,
      real: true, free: true, row: -1 });
  });
  const fh = free.length ? Math.ceil(free.length / k) * (FULL_H + FREE_GAP) - FREE_GAP : 0;
  const order = [...rows.flatMap((r) => r.filter((n) => n.real).map((n) => n.id)), ...free];
  return { box, paths, width: gw, height: gh + (gh && fh ? ROW_GAP : 0) + fh, compact, order, free };
}

/** The leading layers a long graph folds into one line (design §4.4 point 8): with more
 *  than FOLD_ROWS rows of connected packages, every package of the leading rows whose
 *  packages are all done. Decided once, when the graph mounts: a poll never folds or
 *  unfolds it. Returns the hidden packages and the layers they span. */
export function foldedLayers(packages: (LayoutPackage & { state?: string })[]): { wps: string[]; from: number; to: number } | null {
  const ids = new Set(packages.map((p) => p.wp));
  const waited = new Set(packages.flatMap((p) => p.after.filter((a) => ids.has(a))));
  const conn = packages.filter((p) => p.after.some((a) => ids.has(a)) || waited.has(p.wp));
  const levels = [...new Set(conn.map((p) => p.layer))].sort((a, b) => a - b);
  if (levels.length <= FOLD_ROWS) return null;
  const wps: string[] = [];
  let last: number | null = null;
  // keep at least one row of the graph drawn
  for (const l of levels.slice(0, -1)) {
    const row = conn.filter((p) => p.layer === l);
    if (!row.every((p) => p.state === 'done')) break;
    wps.push(...row.map((p) => p.wp));
    last = l;
  }
  return last === null ? null : { wps, from: levels[0], to: last };
}

/** A key that changes only when the drawing's structure does (ids, layers, edges). */
export function structureKey(packages: LayoutPackage[]): string {
  return packages.map((p) => `${p.wp}@${p.layer}<${p.after.join(',')}`).join('|');
}
