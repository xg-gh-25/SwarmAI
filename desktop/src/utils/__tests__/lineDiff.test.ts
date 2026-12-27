/**
 * lineDiff — the diff is right whatever the file's size.
 *
 * Questions: does applying a diff give both texts back, on every path (matched ends, the LCS
 * table, the shortest edit); does an insertion near the top of a very large file read as that
 * insertion, never as every line after it changed; is a very large part that changed almost
 * whole shown as replaced, in bounded time?
 */
import { describe, expect, it } from 'vitest';
import { computeLineDiff, type DiffLine } from '../lineDiff';

const side = (d: DiffLine[], drop: DiffLine['type']) => d.filter((l) => l.type !== drop).map((l) => l.content).join('\n');
const changed = (d: DiffLine[]) => d.filter((l) => l.type !== 'unchanged').map((l) => `${l.type === 'added' ? '+' : '-'}${l.content}`);
const lines = (n: number, of = (i: number) => `line ${i}`) => Array.from({ length: n }, (_, i) => of(i));
function check(a: string, b: string) {
  const d = computeLineDiff(a, b);
  expect(side(d, 'added')).toBe(a);
  expect(side(d, 'removed')).toBe(b);
  // the numbers count each side's own lines
  expect(d.filter((l) => l.type !== 'added').map((l) => l.oldLineNumber)).toEqual(lines(a.split('\n').length, (i) => String(i + 1)).map(Number));
  expect(d.filter((l) => l.type !== 'removed').map((l) => l.newLineNumber)).toEqual(lines(b.split('\n').length, (i) => String(i + 1)).map(Number));
  return d;
}

describe('computeLineDiff', () => {
  it('small texts: what changed and nothing else', () => {
    expect(changed(check('a\nb\nc', 'a\nx\nc'))).toEqual(['-b', '+x']);
    expect(changed(check('', 'a'))).toEqual(['-', '+a']);
    expect(changed(check('a\na\na', 'a\na'))).toHaveLength(1);
    expect(changed(check('same', 'same'))).toEqual([]);
  });

  it('two edits far apart in a file of 12,000 lines are two edits', () => {
    const a = lines(12_000);
    const b = [...a.slice(0, 40), 'new near the top', ...a.slice(40, 11_900), 'changed', ...a.slice(11_901)];
    expect(changed(check(a.join('\n'), b.join('\n')))).toEqual(['+new near the top', '-line 11900', '+changed']);
  });

  it('many scattered edits in a large file give both texts back', () => {
    const a = lines(9_000, (i) => `v${i % 700}`);
    const b = a.flatMap((l, i) => (i % 97 === 0 ? [] : i % 89 === 0 ? [l, `added ${i}`] : [l]));
    const d = check(a.join('\n'), b.join('\n'));
    expect(changed(d).length).toBeLessThan(400);
  });

  it('a large file rewritten whole reads as replaced, soon', () => {
    const t0 = performance.now();
    const d = check(lines(9_000).join('\n'), lines(9_000, (i) => `other ${i}`).join('\n'));
    expect(changed(d)).toHaveLength(18_000);
    expect(performance.now() - t0).toBeLessThan(5_000);
  });
});
