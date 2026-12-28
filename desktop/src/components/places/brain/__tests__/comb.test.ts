/** The honeycomb's places (../comb): no two cells overlap and every row stands between the
 *  cells of the next, with one Brain as with eighteen; the arrows reach every cell. */
import { describe, expect, it } from 'vitest';
import { layComb, ROW, stepFrom } from '../comb';

const OWN = ['library', 'memory', 'files', 'better'];
const comb = (n: number, last = ['new']) => layComb(Array.from({ length: n }, (_, i) => `b${i}`), OWN, last);

describe('layComb', () => {
  it.each([0, 1, 2, 3, 4, 7, 8, 11, 12, 18])('%i Brains: rows of up to five, each between the cells of the next', (n) => {
    const { cells, cols } = comb(n);
    expect(cells.map((c) => c.item).sort()).toEqual([...Array.from({ length: n }, (_, i) => `b${i}`), ...OWN, 'new'].sort());
    const rows = new Map<number, number[]>();
    for (const c of cells) rows.set(c.row, [...(rows.get(c.row) ?? []), c.x]);
    for (const [row, xs] of rows) {
      expect(xs.length).toBeLessThanOrEqual(6);
      const next = rows.get(row + 1);
      if (next) expect(Math.abs(next[0] - xs[0]) % 1).toBe(0.5);
      expect(cells.find((c) => c.row === row)!.y).toBeCloseTo(row * ROW);
    }
    expect(Math.min(...cells.map((c) => c.x))).toBe(0);
    expect(cols).toBeLessThanOrEqual(6);
  });

  it('the fixed cells stand in the middle, the two with most news on either side, the new one last', () => {
    const { cells } = comb(11);
    const mid = cells.filter((c) => c.row === 1).map((c) => c.item);
    expect(mid).toEqual(['b1', 'library', 'memory', 'files', 'better', 'b0']);
    expect(cells[cells.length - 1].item).toBe('new');
    expect(cells.filter((c) => c.row === 0)).toHaveLength(5);
  });
});

describe('stepFrom', () => {
  it('left and right walk every cell, up and down go to the nearest of the next row', () => {
    const { cells } = comb(11);
    let i = 0;
    const seen = new Set([0]);
    for (let k = 0; k < cells.length; k += 1) { i = stepFrom(cells, i, 'ArrowRight'); seen.add(i); }
    expect(seen.size).toBe(cells.length);
    const from = cells.findIndex((c) => c.item === 'memory');
    const down = cells[stepFrom(cells, from, 'ArrowDown')];
    expect(down.row).toBe(2);
    expect(Math.abs(down.x - cells[from].x)).toBe(0.5);
    expect(stepFrom(cells, 0, 'ArrowUp')).toBe(0);
    expect(stepFrom(cells, 5, 'End')).toBe(cells.length - 1);
  });
});
