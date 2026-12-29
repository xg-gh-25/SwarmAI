/**
 * markdownDocument — what must hold when long blocks are cut, which the other tests see for a few
 * documents only: here every limit is small, so that nearly every random document is cut.
 *
 * Questions: is each line of the text in exactly one block, and does the block name the lines its
 * text is on (an edit writes those); is the end reached; after up to three edits, also while it is
 * still being read, is each line in the kind of block a fresh reading puts it in?
 */
import { afterAll, beforeAll, expect, it } from 'vitest';
import fc from 'fast-check';
import { LIMITS, MarkdownDocument, type Block } from '../markdownDocument';

const real = { ...LIMITS };
beforeAll(() => { Object.assign(LIMITS, { part: 60, firstPart: 40, longBlock: 90, longTable: 60, cutTo: 30, plainFrom: 120, cells: 8 }); });
afterAll(() => { Object.assign(LIMITS, real); });

const LINES = ['', '', 'words and more of them', 'more words', '- entry', '- other', '  - inside', '    deep', '  goes on', '1. first', '3. third', '# Heading', '===', '---', '> quote', '> - in it', '```', '```sh', '~~~',
 '| a | b |\n|---|---|', '|---|---|', '| 1 | 2 |', '| 3 | 4 |', '| long cell of it | with words |', 'x'.repeat(100), `| ${'y'.repeat(95)} | z |`, `- ${'z'.repeat(100)}`, '<div>', '</div>', '<!-- note', '-->', '<pre>', '</pre>', '[ref]: https://e.com', '[words][ref]', '[^1]: a note', 'text[^1]', '$$', '\tcode', '-', '[^2]: more'];
const some = fc.array(fc.constantFrom(...LINES), { maxLength: 45 });
const text = fc.oneof(some, fc.tuple(some, fc.constantFrom(...LINES), fc.integer({ min: 5, max: 30 }), some).map(([a, l, n, b]) => [...a, ...Array.from({ length: n }, () => l), ...b])).map((l) => l.join('\n'));
const ends = fc.constantFrom('\n', '\n', '\r\n');
/** *steps*: the next edit comes after so many. */
function read(t: string, from?: MarkdownDocument, steps = Infinity) {
  const d = new MarkdownDocument(t, from);
  for (let i = 0; !d.done && i < steps; i++) { if (i > 4000) throw new Error('never read to its end'); d.step(60); }
  return d;
}
function holds(d: MarkdownDocument) {
  const lines = d.text.split(/\r\n|\n/);
  const eol = d.text.includes('\r\n') ? '\r\n' : '\n';
  const seen = new Map<number, Block>();
  let end = 0;
  for (const b of d.blocks) {
    if (b.kind === 'notes') continue;
    if (!b.fixed) expect(d.text.slice(b.start, b.end), 'lines').toBe(lines.slice(b.from - 1, b.to).join(eol));
    if (b.start < end) expect(/^h[12]$/.test(b.kind), 'order').toBe(true); end = Math.max(end, b.end); // the parser: a title under an address begins with it
    for (let l = b.from; l <= b.to; l++) { if (seen.has(l) && seen.get(l)!.kind !== '') expect(b.plain && seen.get(l)!.plain, `line ${l} twice`).toBe(true); seen.set(l, b); }
  }
  if (d.done) lines.forEach((l, i) => { if (l.trim()) expect(seen.has(i + 1), `line ${i + 1} (${l.slice(0, 20)}) lost`).toBe(true); });
  expect(new Set(d.blocks.map((b) => b.id)).size, 'ids').toBe(d.blocks.length);
  d.blocks.forEach((b, i) => { if (b.wentOn) expect(d.blocks[i - 1]?.to, `went on ${i}`).toBe(b.kind === 'notes' ? Infinity : b.fixed && d.blocks[i - 1]?.to === b.from ? b.from : b.from - 1); });
}
/** The kind of block each line is in. */
const kinds = (d: MarkdownDocument) => {
  const out: string[] = [];
  for (const b of d.blocks) if (b.kind !== 'notes') for (let l = b.from; l <= b.to; l++) out[l] = `${b.kind}${b.plain ? ' plain' : ''}`;
  return Array.from(out, (k) => k ?? '-');
};
const change = fc.record({ at: fc.nat(), cut: fc.nat({ max: 60 }), put: fc.array(fc.constantFrom(...LINES), { maxLength: 4 }).map((l) => l.join('\n')), steps: fc.constantFrom(1, 2, 5, 10000) });
/** Found by more runs than these. */
const MET: [string, string, { at: number; cut: number; put: string; steps: number }[]][] = [
  // two lines of a long paragraph become one: where it was cut is no line's beginning any more
  [Array.from({ length: 16 }, () => 'more words').join('\n'), '\n', [{ at: 640285728, cut: 6, put: '', steps: 5 }]],
  // written again while the rows of a cut table are being read
  [`[words][ref]\n| ${'y'.repeat(95)} | z |\n${Array.from({ length: 5 }, () => '| a | b |\n|---|---|').join('\n')}`, '\n', [{ at: 0, cut: 0, put: '-->', steps: 5 }]],
  // something else begins right under the rows, in the part that is read as rows
  ['| a | b |\n|---|---|\ntext[^1]\n\n\n\n\n\n[^1]: a note\n[words][ref]\n\n| 3 | 4 |\n```sh\n3. third\n', '\n',
    [{ at: 487959791, cut: 40, put: '[words][ref]', steps: 1 }, { at: 1740209837, cut: 0, put: '| 1 | 2 |', steps: 5 }]],
];
it('every line is in one block and in the right one, whatever is cut, and after edits that come while it is read', () => {
  fc.assert(fc.property(text, ends, fc.array(change, { maxLength: 3 }), (t, e, cs) => {
    let now = t.replace(/\n/g, e);
    let d = read(now, undefined, cs[0]?.steps);
    holds(d);
    for (const [i, c] of cs.entries()) {
      let at = c.at % (now.length + 1);
      if (now[at - 1] === '\r') at -= 1;
      let to = Math.min(now.length, at + c.cut);
      if (now[to] === '\n' && now[to - 1] === '\r') to += 1;
      now = now.slice(0, at) + c.put.replace(/\n/g, e) + now.slice(to);
      d = read(now, d, cs[i + 1]?.steps);
      holds(d);
      if (!d.done) continue;
      const fresh = kinds(read(now));
      // what is shown as its text for want of a better place to cut may be so in one of the two only,
      // and a title of many lines is one by its last line, which only one of them may have with it
      const same = (k = 'plain') => (/^h[12]$/.test(k) ? 'p' : k);
      kinds(d).forEach((k, l) => { if (!/plain/.test(same(k) + same(fresh[l]))) expect([l, same(k)]).toEqual([l, same(fresh[l])]); });
    }
  }), { numRuns: 1500, seed: 20261228, examples: MET });
}, 60_000);
