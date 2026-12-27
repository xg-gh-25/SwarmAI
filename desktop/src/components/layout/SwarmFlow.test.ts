/**
 * strandGeometry: what the light strand draws for the places of the elements.
 * - exactly the way from Swarm to where the person is is lit;
 * - a spark per working chat, never more than MAX_SPARKS, none while a bar takes the row;
 * - it stays finite and in order when the tabs scroll, are squeezed or are gone.
 */
import { describe, expect, it } from 'vitest';
import * as fc from 'fast-check';
import { MAX_SPARKS, strandGeometry, type StrandInput, type TabBox } from './SwarmFlow';

const box = (l: number, t: number, w: number, h: number) => ({ l, r: l + w, t, b: t + h });
const tab = (l: number, over: Partial<TabBox> = {}): TabBox => ({ ...box(l, 6, 120, 34), current: false, working: false, marked: false, ...over });
const base: StrandInput = {
  key: box(8, 4, 150, 40), logoX: 30,
  stops: [box(8, 60, 150, 90), box(8, 164, 150, 36), box(8, 210, 150, 36), box(8, 256, 150, 36)],
  litStop: -1, bar: null, tabs: [tab(200, { current: true }), tab(330), tab(460)], rowTop: 46, pageOpen: false,
};
const lit = (i: StrandInput) => strandGeometry(i).shapes.filter((s) => s.lit);

describe('strandGeometry', () => {
  it('in the chats: the way to the current tab is lit, none of the nav is', () => {
    const shapes = lit(base);
    expect(shapes.length).toBeGreaterThan(0);
    expect(shapes.some((s) => s.kind === 'fill')).toBe(true);
    expect(shapes.every((s) => !/^M30 /.test(s.d))).toBe(true);
  });

  it('on a page: the nav is lit down to its key and the way to the tab is dim', () => {
    const down = lit({ ...base, bar: box(170, 4, 900, 42), litStop: 2, pageOpen: true }).filter((s) => /^M30 /.test(s.d));
    expect(down).toHaveLength(3);
    expect(lit({ ...base, litStop: 2, pageOpen: true }).some((s) => s.kind === 'fill')).toBe(false);
  });

  it('a bar takes the row: it is always lit, and no tab or spark is drawn', () => {
    const g = strandGeometry({ ...base, bar: box(170, 4, 900, 42), tabs: [tab(200, { working: true })] });
    expect(g.sparks).toEqual([]);
    expect(g.shapes.filter((s) => s.kind === 'dot' || s.kind === 'fill')).toEqual([]);
    expect(g.shapes.filter((s) => s.lit)).toHaveLength(1);
  });

  it('a spark for each working chat, at most MAX_SPARKS', () => {
    expect(strandGeometry(base).sparks).toHaveLength(0);
    expect(strandGeometry({ ...base, tabs: [tab(200, { working: true }), tab(330)] }).sparks).toHaveLength(1);
    const many = Array.from({ length: 12 }, (_x, i) => tab(200 + i * 60, { working: true }));
    expect(strandGeometry({ ...base, tabs: many }).sparks).toHaveLength(MAX_SPARKS);
  });

  it('no tab: only the way down', () => {
    expect(strandGeometry({ ...base, tabs: [] }).shapes.every((s) => s.kind === 'body' || s.kind === 'line')).toBe(true);
  });

  it('draws numbers for any place of the tabs', () => {
    fc.assert(fc.property(fc.array(fc.record({ l: fc.integer({ min: -400, max: 3000 }), current: fc.boolean(), working: fc.boolean(), marked: fc.boolean() }), { maxLength: 15 }),
      fc.integer({ min: 20, max: 80 }), (ts, rowTop) => {
        const g = strandGeometry({ ...base, rowTop, tabs: ts.map(({ l, ...o }) => tab(l, o)) });
        for (const d of [...g.shapes, ...g.sparks].map((s) => s.d)) expect(d).not.toMatch(/NaN|Infinity|undefined/);
        for (const s of g.sparks) expect(s.dur).toBeGreaterThan(0);
      }));
  });
});
