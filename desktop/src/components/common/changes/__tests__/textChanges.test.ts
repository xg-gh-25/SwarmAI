/**
 * textChanges — which blocks changed, which words, and taking one change back.
 *
 * Methodology: the pure functions on small documents; the blocks come from the preview's own
 * parser (blockLines), and one 400 KB document is timed.
 *
 * Questions: is a change one block, a block added, or lines gone; is an unchanged block none;
 * does taking one back give its lines their old text and leave every other byte, CRLF and the
 * end of the file too; does taking all back give the old text; where did a line go?
 */
import { describe, it, expect } from 'vitest';
import { blockLines } from '../../blockEdit/markdownBlocks';
import { changesOf, lineNow, placeOf, takeBack, wordDiff, wordsOf } from '../textChanges';
import { plainText } from '../rehypeChanges';

const DOC = '# Title\n\nFirst paragraph here.\n\n- one\n- two\n- three\n\nSecond paragraph.\n\nLast one.\n';
const of = (before: string, now: string) => changesOf(before, now, blockLines(now));
const said = (before: string, now: string) => of(before, now).list.map((c) => [c.kind, c.blocks.map((b) => `${b.from}-${b.to}`).join()]);

describe('what is one change', () => {
  it.each([
    ['a paragraph', DOC.replace('First', 'The first'), [['changed', '3-3']]],
    ['two items of one list', DOC.replace('one\n-', '1\n-').replace('three', '3'), [['changed', '5-7']]],
    ['an item that is gone', DOC.replace('- two\n', ''), [['changed', '5-6']]],
    ['a block added', DOC.replace('Second', 'New.\n\nSecond'), [['added', '9-9']]],
    ['two blocks added at once', DOC.replace('Second', 'New.\n\nNewer.\n\nSecond'), [['added', '9-9'], ['added', '11-11']]],
    ['a block that is gone', DOC.replace('Second paragraph.\n\n', ''), [['removed', '']]],
    ['two paragraphs', DOC.replace('First', '1st').replace('Last', 'Final'), [['changed', '3-3'], ['changed', '11-11']]],
    ['a paragraph changed, one added right before it', DOC.replace('First', 'New.\n\nThe first'), [['added', '3-3'], ['changed', '5-5']]],
    ['a paragraph changed, one added right after it', DOC.replace('First paragraph here.', 'The first paragraph here.\n\nNew.'), [['changed', '3-3'], ['added', '5-5']]],
    ['a paragraph with nothing left of it in two', DOC.replace('First paragraph here.', 'Alpha beta.\n\nGamma delta.'), [['changed', '3-3,5-5']]],
    ['only line endings', DOC.replace(/\n/g, '\r\n'), []],
    ['only a blank line', DOC.replace('\n\nLast', '\n\n\nLast'), []],
  ])('%s', (_n, now, want) => { expect(said(DOC, now)).toEqual(want); });
});

describe('taking one back', () => {
  const now = DOC.replace('First', 'The first').replace('- two\n', '').replace('Second', 'New.\n\nSecond').replace('Last one.', 'The end.');

  it('changes only its lines', () => {
    const { list } = of(DOC, now);
    expect(list).toHaveLength(4);
    expect(takeBack(now, list[0])).toBe(now.replace('The first', 'First'));
    expect(takeBack(now, list[1])).toBe(now.replace('- three', '- two\n- three'));
    expect(takeBack(now, list[2])).toBe(now.replace('New.\n\n', ''));
    expect(takeBack(now, list[3])).toBe(now.replace('The end.', 'Last one.'));
  });

  it.each([['before', 'New.\n\nThe first paragraph here.', 0, 1], ['after', 'The first paragraph here.\n\nNew.', 1, 0]])(
    'a paragraph added right %s a changed one: each by itself', (_n, both, added, changed) => {
      const text = DOC.replace('First paragraph here.', both);
      const { list } = of(DOC, text);
      expect(takeBack(text, list[added])).toBe(DOC.replace('First', 'The first'));
      expect(takeBack(text, list[changed])).toBe(text.replace('The first', 'First'));
    });

  it('keeps the file\'s own line ends', () => {
    const crlf = now.replace(/\n/g, '\r\n');
    const { list } = of(DOC, crlf);
    expect(takeBack(crlf, list[1])).toBe(crlf.replace('- three', '- two\r\n- three'));
    expect(takeBack(crlf, list[2])).toBe(crlf.replace('New.\r\n\r\n', ''));
  });

  it.each([['a', 'a\nb'], ['a\n', 'a\nb\n'], ['a\nb', 'a'], ['a\nb\n', 'b\n'], ['a\nb', 'x\nb'], ['', 'a\n'], ['a\n', '']])(
    'one by one, until the old text is there: %j → %j', (before, after) => {
      let text = after;
      for (let n = 0; n < 5 && text !== before; n++) text = takeBack(text, changesOf(before, text).list[0]);
      expect(text).toBe(before);
    });

  it('all of them, from any end', () => {
    for (const pick of [0, -1]) {
      let text = now;
      for (let list = of(DOC, text).list; list.length; list = of(DOC, text).list) text = takeBack(text, list.at(pick)!);
      expect(text).toBe(DOC);
    }
  });
});

it('a line that only moved is found where it is now, one that changed where its place is', () => {
  const changes = of(DOC, `New top.\n\n${DOC.replace('Second', '2nd')}`);
  expect(lineNow(changes, 3)).toBe(5);
  expect(placeOf(changes, 3)).toEqual({ line: 5, change: -1 });
  expect(lineNow(changes, 9)).toBeNull();
  expect(placeOf(changes, 9)).toEqual({ line: 11, change: 1 });
});

describe('the words of a change', () => {
  const words = (t: string) => wordsOf(t).map((w) => t.slice(w.at, w.end));
  const diff = (before: string, now: string) => {
    const w = words(now);
    const { added, gone } = wordDiff(before, w);
    return { new: w.filter((_, i) => added[i]).join(' '), gone: [...gone.values()].join(' | ') };
  };
  it.each([
    ['one word', 'The opening paragraph is long.', 'The opening paragraph is short.', { new: 'short', gone: 'long' }],
    ['words added', 'We ship today.', 'We ship it today.', { new: 'it', gone: '' }],
    ['words gone', 'We really ship today.', 'We ship today.', { new: '', gone: 'really' }],
    ['by character without spaces', '今天有十七件事等你', '今天有七件事等我', { new: '我', gone: '十 | 你' }],
    ['another sentence', 'Alpha beta gamma delta.', 'Nothing of that is here.', { new: 'Nothing of that is here .', gone: 'Alpha beta gamma delta.' }],
    ['the same', 'Same.', 'Same.', { new: '', gone: '' }],
  ])('%s', (_n, before, now, want) => { expect(diff(before, now)).toEqual(want); });

  it('are read without their markup', () => {
    expect(plainText(['- a **bold** `code` [link](http://x)'])).toBe('a bold code link');
    expect(plainText(['| a | *b* |'], 'table')).toBe('a  b');
    expect(plainText(['    - deep item'])).toBe('deep item');
    expect(plainText(['x = `1`'], 'pre')).toBe('x = `1`');
  });
});

it('old words made to be slow to read are read at once', () => {
  const from = performance.now();
  for (let n = 0; n < 6; n++) plainText(['[^'.repeat(9_000)]);
  expect(plainText(['[^'.repeat(100_000)])).toHaveLength(200_000);       // past the limit: as it is
  expect(performance.now() - from).toBeLessThan(1600);
});

it('a 400 KB document is compared in under a tenth of a second', () => {
  const line = (i: number) => `Paragraph ${i} says something about the ${i % 7}th thing and goes on for a while longer.`;
  const lines = Array.from({ length: 5200 }, (_, i) => (i % 2 ? '' : line(i)));
  const before = lines.join('\n');
  const now = lines.map((l, i) => (i % 260 === 0 ? `${l} Changed.` : l)).join('\n');
  expect(before.length).toBeGreaterThan(200_000);
  changesOf(before.slice(0, 5000), now.slice(0, 5000));                        // warm
  const big = [before.repeat(2), now.repeat(2)];
  expect(big[0].length).toBeGreaterThan(400_000);
  const from = performance.now();
  const { list } = changesOf(big[0], big[1]);
  const took = performance.now() - from;
  console.info(`400 KB: ${took.toFixed(0)} ms, ${list.length} changes`);
  expect(list).toHaveLength(40);
  expect(took).toBeLessThan(process.env.CI ? 400 : 100);
});

it('a changed line with a paragraph added right above it: its own place, not the added one\'s', () => {
  const changes = of(DOC, DOC.replace('First', 'New.\n\nThe first'));
  expect(placeOf(changes, 3)).toEqual({ line: 5, change: 1 });
});

describe('a turn that went through a long list', () => {
  const list = (n: number, of: (i: number) => string) => Array.from({ length: n }, (_, i) => of(i)).join('\n');
  const lines = (n: number) => Array.from({ length: n }, (_, i) => ({ from: i + 1, to: i + 1 }));
  /** Every change taken back, from the last to the first. */
  const back = (now: string, all: ReturnType<typeof changesOf>['list']) => all.reduceRight((t, c) => takeBack(t, c), now);
  const entry = (i: number) => `- **Entry ${i}:** what was decided and why it holds, in some words.`;

  it('is one change for each entry, with its own old text, and is told in no time', () => {
    const before = list(1000, entry);
    const now = list(1000, (i) => `${entry(i)} (2026-12-28)`);
    const at = performance.now();
    const { list: all } = changesOf(before, now, lines(1000));
    expect(performance.now() - at).toBeLessThan(1500); // 0.1 s; over a minute when each is compared with all
    expect(all).toHaveLength(1000);
    expect(all[700]).toMatchObject({ kind: 'changed', blocks: [{ from: 701, to: 701 }], hunks: [{ old: [entry(700)], oldFrom: 701, from: 701, to: 701 }] });
    expect(back(now, all)).toBe(before);
  });

  it('also where every character is a word, and only a few entries in a row were changed', () => {
    const han = '画布打开很长的文档时只画出屏幕附近的部分其余的分成小段慢慢读入不会卡住输入也不会让位置跳动';
    const before = list(80, (i) => `- ${i} ${han.repeat(50)}`);
    const now = before.split('\n').map((l, i) => (i % 8 ? `${l}改` : l)).join('\n');
    const at = performance.now();
    const { list: all } = changesOf(before, now, lines(80));
    expect(performance.now() - at).toBeLessThan(1000); // 0.05 s; 4 s when each is compared with all
    expect(all).toHaveLength(70);
    expect(back(now, all)).toBe(before);
  });

  it('an entry that was put in between is new, one that is gone goes with the one before it', () => {
    const before = list(40, entry);
    const now = list(40, (i) => (i === 20 ? '' : `${i === 10 ? '- a new one\n' : ''}${entry(i)} More.`)).replace('\n\n', '\n');
    const { list: all } = changesOf(before, now, lines(40));
    expect(all.filter((c) => c.kind === 'added').map((c) => c.blocks[0].from)).toEqual([11]);
    expect(all.find((c) => c.hunks[0].old.length === 2)!.hunks[0].old).toEqual([entry(19), entry(20)]);
    expect(back(now, all)).toBe(before);
  });

  it('entries that all begin otherwise stand for the ones in their place', () => {
    const now = list(300, (i) => `- [x] ${i} rewritten`);
    const { list: all } = changesOf(list(300, entry), now, lines(300));
    expect(all).toHaveLength(300);
    expect(all[200].hunks[0].old).toEqual([entry(200)]);
    expect(back(now, all)).toBe(list(300, entry));
  });

  it('more lines than the comparison follows: those that are the same are no change', () => {
    const before = list(16_000, entry);
    const now = list(16_000, (i) => (i % 4 ? entry(i) : `${entry(i)} More.`));
    const { list: all } = changesOf(before, now, lines(16_000));
    expect(all).toHaveLength(4000);
    expect(all[1]).toMatchObject({ blocks: [{ from: 5, to: 5 }], hunks: [{ old: [entry(4)] }] });
  });
});
