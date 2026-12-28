/**
 * comb — where each cell of the honeycomb stands. The middle row holds what goes with the
 * person, the two Brains that learned most on either side of it; the other Brains fill the
 * rows above and below, and the last cell makes a new one. Rows of up to five (the middle one six), each shifted by
 * half a cell against the next, so one to three Brains stand as well as eighteen.
 *
 * Units: one cell is 1 wide; a row is ROW lower than the one before.
 *
 * @exports layComb, stepFrom, Placed, Comb, ROW, HIGH
 */

/** A pointed hexagon 1 wide is this high; the next row starts at three quarters of it. */
export const HIGH = 2 / Math.sqrt(3);
export const ROW = HIGH * 0.75;
const PER_ROW = 5;

/** `x`, `y`: the left and top of the cell; `row`, `at`: its place for the arrow keys. */
export interface Placed<T> { item: T; x: number; y: number; row: number; at: number }
export interface Comb<T> { cells: Placed<T>[]; cols: number; height: number }

/** `brains` in order of news, `own` the fixed cells, `last` what ends the honeycomb. */
export function layComb<T>(brains: T[], own: T[], last: T[]): Comb<T> {
  const [first, second, ...others] = brains;
  const middle = [...(second ? [second] : []), ...own, ...(first ? [first] : [])];
  const rest = [...others, ...last];
  const n = Math.ceil(rest.length / PER_ROW);
  const above = Math.floor(n / 2);
  // the rows as even as they go, the longer ones next to the middle
  const near = Array.from({ length: n }, (_, i) => i).sort((a, b) => dist(a) - dist(b) || b - a);
  const size = Array<number>(n).fill(Math.floor(rest.length / Math.max(n, 1)));
  near.slice(0, rest.length % Math.max(n, 1)).forEach((i) => { size[i] += 1; });
  function dist(i: number) { return i < above ? above - i : i - above + 1; }

  const rows: T[][] = [];
  let from = 0;
  size.forEach((k, i) => {
    if (i === above) rows.push(middle);
    rows.push(rest.slice(from, from += k));
  });
  if (above === n) rows.push(middle);
  const mid = rows.indexOf(middle);

  const starts = rows.map((r, i) => {
    const free = (middle.length - r.length) / 2;
    const half = Math.abs(i - mid) % 2 === 1;                    // must stand between the cells of its neighbour
    const fits = half === (free % 1 !== 0);
    return fits ? free : free - 0.5;
  });
  const left = Math.min(...starts);
  const cells = rows.flatMap((r, row) => r.map((item, at) => ({ item, row, at, x: starts[row] - left + at, y: row * ROW })));
  return { cells, cols: Math.max(...cells.map((c) => c.x + 1)), height: (rows.length - 1) * ROW + HIGH };
}

/** The cell an arrow key goes to from `i`; `i` itself at the edge. */
export function stepFrom<T>(cells: Placed<T>[], i: number, key: string): number {
  const c = cells[i];
  if (key === 'ArrowRight') return Math.min(i + 1, cells.length - 1);
  if (key === 'ArrowLeft') return Math.max(i - 1, 0);
  if (key === 'Home') return 0;
  if (key === 'End') return cells.length - 1;
  const to = c.row + (key === 'ArrowDown' ? 1 : -1);
  let best = i, gap = Infinity;
  cells.forEach((o, k) => { if (o.row === to && Math.abs(o.x - c.x) < gap) { gap = Math.abs(o.x - c.x); best = k; } });
  return best;
}
