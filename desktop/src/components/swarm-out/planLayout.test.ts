/**
 * planLayout (design docs/design/2026-11-30-plan-dag-in-chat.md §4.4, §6.1 V10). Questions:
 *  - for any plan a generator makes (1-20 packages: fan-in, fan-out, edges that skip
 *    rows, a row of 19) at any width from 320 to 1200px: do no two boxes overlap, does
 *    every box sit inside the graph, is every path free of NaN, is there one path per
 *    ``after``, and does the same input give the same output?
 *  - does an edge that skips a row pass a slot of its own in every row between (never a
 *    node)?
 *  - is the grid band exactly the packages nothing connects, and do twenty of them stay
 *    within the width in rows of five?
 *  - is a graph narrower than 100px a node compact, and does a long chain fold only the
 *    leading rows that are all done?
 * The generator only makes the shapes it can make, so the mock's six plans are fixed
 * cases too.
 */
import { describe, expect, it } from 'vitest';
import { BAND_MAX, MIN_W, SLOT, TITLE_FROM, foldedLayers, planLayout, structureKey, type LayoutPackage, type PlanLayout } from './planLayout';

/** core/dispatch_plan.layers: 0 without ``after``, else one more than its highest upstream. */
function withLayers(spec: [string, string[]][]): LayoutPackage[] {
  const after = new Map(spec);
  const layer = new Map<string, number>();
  const of = (wp: string): number => {
    if (!layer.has(wp)) layer.set(wp, 1 + Math.max(-1, ...(after.get(wp) ?? []).map(of)));
    return layer.get(wp) as number;
  };
  return spec.map(([wp, a]) => ({ wp, after: a, layer: of(wp) }));
}

/** A small deterministic random source (mulberry32). */
function rng(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** A random DAG of n packages: each may wait for up to three earlier ones. */
function randomPlan(n: number, r: () => number): LayoutPackage[] {
  const spec: [string, string[]][] = [];
  for (let i = 0; i < n; i++) {
    const ups = new Set<string>();
    const k = Math.floor(r() * 4);
    for (let j = 0; j < k && i > 0; j++) ups.add(`W${1 + Math.floor(r() * i)}`);
    spec.push([`W${i + 1}`, [...ups]]);
  }
  return withLayers(spec);
}

const SHAPES: Record<string, LayoutPackage[]> = {
  single: withLayers([['W1', []]]),
  fanIn: withLayers([...Array.from({ length: 8 }, (_, i) => [`W${i + 1}`, []] as [string, string[]]),
    ['W9', ['W1', 'W2', 'W3', 'W4', 'W5', 'W6', 'W7', 'W8']]]),
  fanOut19: withLayers([['W1', []], ...Array.from({ length: 19 }, (_, i) => [`W${i + 2}`, ['W1']] as [string, string[]])]),
  skip: withLayers([['W1', []], ['W2', ['W1']], ['W3', ['W2']], ['W4', ['W1', 'W3']]]),
  twentyFree: withLayers(Array.from({ length: 20 }, (_, i) => [`W${i + 1}`, []] as [string, string[]])),
  diamond: withLayers([['W1', []], ['W2', ['W1']], ['W3', ['W1']], ['W4', ['W2', 'W3']]]),
};

/** the mock's cases (docs/design/2026-11-30-plan-dag-in-chat-mock.html) */
const MOCK: Record<string, LayoutPackage[]> = {
  case1: withLayers([['W1', []], ['W2', []]]),
  case2: withLayers([['W1', []], ['W2', []], ['W3', ['W1', 'W2']], ['W4', []], ['W5', ['W4']]]),
  case3: withLayers([['W1', []], ['W2', []], ['W3', []], ['W4', []], ['W5', []], ['W6', ['W1', 'W2']], ['W7', ['W3']],
    ['W8', ['W4']], ['W9', ['W2', 'W5']], ['W10', ['W6', 'W7']], ['W11', ['W8']], ['W12', ['W9', 'W3']]]),
  case4: (() => {
    const after4 = [[], [], [], [], [], [], [], [], ['W1', 'W2'], ['W2'], ['W3', 'W4'], ['W5'], ['W6', 'W7'], ['W8'],
      ['W9', 'W10'], ['W11'], ['W12', 'W13'], ['W14', 'W4'], ['W15', 'W16'], ['W17', 'W18']];
    return withLayers(after4.map((a, i) => [`W${i + 1}`, a] as [string, string[]]));
  })(),
  case5: withLayers([['W1', []]]),
  case2Write: withLayers([['W1', []], ['W2', []], ['W3', ['W1', 'W2']], ['W4', []], ['W5', ['W4']]]),
};

function overlaps(a: { x: number; y: number; w: number; h: number }, b: { x: number; y: number; w: number; h: number }) {
  const e = 0.001;
  return a.x < b.x + b.w - e && b.x < a.x + a.w - e && a.y < b.y + b.h - e && b.y < a.y + a.h - e;
}

/** Every invariant of the header, for one plan at one width. */
function check(packages: LayoutPackage[], width: number): PlanLayout {
  const L = planLayout(packages, width);
  const boxes = [...L.box.values()];
  for (let i = 0; i < boxes.length; i++) {
    const b = boxes[i];
    expect(b.x).toBeGreaterThanOrEqual(-0.001);
    expect(b.x + b.w).toBeLessThanOrEqual(L.width + 0.001);
    expect(b.y + b.h).toBeLessThanOrEqual(L.height + 0.001);
    for (let j = i + 1; j < boxes.length; j++) {
      expect(overlaps(b, boxes[j]), `${b.id} overlaps ${boxes[j].id} at ${width}px`).toBe(false);
    }
  }
  for (const p of L.paths) expect(p.d).not.toMatch(/NaN|undefined|Infinity/);
  expect(L.paths).toHaveLength(packages.reduce((s, p) => s + p.after.length, 0));
  // an edge that skips rows has a slot of its own in each row between, and passes it
  for (const p of L.paths) {
    const ru = (L.box.get(p.u) as { row: number }).row;
    const rv = (L.box.get(p.v) as { row: number }).row;
    expect(p.via).toHaveLength(rv - ru - 1);
    for (const id of p.via) {
      const s = L.box.get(id);
      expect(s && !s.real && s.w === SLOT).toBe(true);
      expect(p.d).toContain(`${(s as { x: number }).x + SLOT / 2},${(s as { y: number }).y}`);
    }
  }
  // the band: exactly the packages nothing connects
  const waited = new Set(packages.flatMap((p) => p.after));
  expect(L.free).toEqual(packages.filter((p) => !p.after.length && !waited.has(p.wp)).map((p) => p.wp));
  expect(L.order.slice().sort()).toEqual(packages.map((p) => p.wp).sort());
  // the same input, the same output
  const again = planLayout(packages.map((p) => ({ ...p, after: [...p.after] })), width);
  expect(again.paths).toEqual(L.paths);
  expect([...again.box.entries()]).toEqual([...L.box.entries()]);
  return L;
}

const WIDTHS = [320, 420, 620, 940, 1200];

describe('planLayout (V10)', () => {
  it('lays out any generated plan without overlap, NaN or a lost edge, the same each time', () => {
    const r = rng(20261130);
    for (let n = 1; n <= 20; n++) {
      for (let k = 0; k < 6; k++) {
        const plan = randomPlan(n, r);
        for (const w of WIDTHS) check(plan, w);
      }
    }
  });

  it('holds for the named shapes and the mock’s six plans', () => {
    for (const plan of [...Object.values(SHAPES), ...Object.values(MOCK)]) {
      for (const w of [...WIDTHS, 1000, 700]) check(plan, w);
    }
  });

  it('routes an edge that skips a row through a slot, not over the row’s node', () => {
    const L = check(SHAPES.skip, 940);
    const long = L.paths.find((p) => p.u === 'W1' && p.v === 'W4');
    expect(long?.via).toEqual(['W1>W4#1', 'W1>W4#2']);
    const w2 = L.box.get('W2');
    const slot = L.box.get('W1>W4#1');
    expect(w2 && slot && w2.row === slot.row && !overlaps(w2, slot)).toBe(true);
    // the mock's W3 -> W12 skips row 1
    const m = check(MOCK.case3, 940);
    expect(m.paths.find((p) => p.u === 'W3' && p.v === 'W12')?.via).toEqual(['W3>W12#1']);
  });

  it('puts the packages nothing connects in a band of rows of five, within the width', () => {
    const L = check(SHAPES.twentyFree, 940);
    const ys = new Set([...L.box.values()].map((b) => b.y));
    expect(ys.size).toBe(Math.ceil(20 / BAND_MAX));
    expect(L.width).toBe(940);
    expect(Math.max(...[...L.box.values()].map((b) => b.x + b.w))).toBeLessThanOrEqual(940);
    // dispatch-many's two: one band row, no graph
    const two = check(MOCK.case1, 940);
    expect(two.free).toEqual(['W1', 'W2']);
    expect(two.paths).toEqual([]);
  });

  it('narrows the nodes with the width, shows titles from 100px, and scrolls past 64px', () => {
    const at = (w: number) => planLayout(MOCK.case3, w);
    expect(at(940).compact).toBe(false);
    expect(at(420).compact).toBe(true);
    const node = (L: PlanLayout) => [...L.box.values()].find((b) => b.real && !b.free) as { w: number };
    expect(node(at(940)).w).toBeGreaterThanOrEqual(TITLE_FROM);
    expect(node(at(420)).w).toBeLessThan(TITLE_FROM);
    // a fan-out of 19 at 320px: 64px nodes, the graph wider than the space (it scrolls)
    const wide = check(SHAPES.fanOut19, 320);
    expect(node(wide).w).toBe(MIN_W);
    expect(wide.width).toBeGreaterThan(320);
  });

  it('keeps the plan’s order within a row when nothing pulls a node elsewhere', () => {
    const L = planLayout(MOCK.case2, 940);
    const row0 = [...L.box.values()].filter((b) => b.row === 0).sort((a, b) => a.x - b.x).map((b) => b.id);
    expect(row0).toEqual(['W1', 'W2', 'W4']);
  });

  it('folds only the leading rows that are all done, of a graph of more than six rows', () => {
    const chain = withLayers(Array.from({ length: 8 }, (_, i) => [`W${i + 1}`, i ? [`W${i}`] : []] as [string, string[]]));
    const states = (done: number) => chain.map((p, i) => ({ ...p, state: i < done ? 'done' : 'sent' }));
    expect(foldedLayers(states(3))).toEqual({ wps: ['W1', 'W2', 'W3'], from: 0, to: 2 });
    expect(foldedLayers(states(0))).toBeNull();
    expect(foldedLayers(states(8))?.wps).toHaveLength(7);           // one row stays drawn
    expect(foldedLayers(MOCK.case4.map((p) => ({ ...p, state: 'done' })))).toBeNull();   // four rows
    const L = planLayout(chain, 940, new Set(['W1', 'W2', 'W3']));
    expect([...L.box.keys()].filter((k) => !k.includes('>')).sort()).toEqual(['W4', 'W5', 'W6', 'W7', 'W8']);
    expect(L.paths.map((p) => `${p.u}>${p.v}`)).toEqual(['W4>W5', 'W5>W6', 'W6>W7', 'W7>W8']);
    expect(L.free).toEqual([]);                                      // W4 stays in the graph
  });

  it('keys the structure, not the states', () => {
    const a = structureKey(MOCK.case2);
    expect(structureKey(MOCK.case2.map((p) => ({ ...p, state: 'done' } as LayoutPackage)))).toBe(a);
    expect(structureKey(MOCK.case2.map((p) => (p.wp === 'W5' ? { ...p, after: ['W1'] } : p)))).not.toBe(a);
  });
});
