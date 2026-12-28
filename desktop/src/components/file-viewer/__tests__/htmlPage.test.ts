/**
 * htmlPage — what the app takes from an HTML page's messages.
 *
 * Methodology: `readPageMessage` on hand-made messages, valid and not. The page can post
 * anything (its scripts share a window with ours), so every field is tried out of bounds.
 *
 * Questions: is a message of another load, another shape or another size dropped; can a
 * forged one carry more than its fields; is the hash that goes into the frame's address
 * nothing but a fragment? Does each name in the page's scripts (templates/canvas/, which no
 * other check reads) stand for one thing?
 */
import { readFileSync } from 'node:fs';
import { Linter } from 'eslint';
import { describe, it, expect } from 'vitest';
import { pageNonce, readPageMessage } from '../htmlPage';

const N = 'abc';
const msg = (t: string, m: object = {}) => ({ swarmCanvas: 1, n: N, t, ...m });
const rect = [0.1, 0.2, 0.3, 0.04];
const spot = { text: 'hello', path: 'body > p', rect };
const place = { x: 1, y: 2, hash: '#a', inner: [] };

describe('readPageMessage', () => {
  it('reads the messages of the page\'s script', () => {
    expect(readPageMessage(msg('hello', { ...place, pages: 3, page: 2 }), N)).toEqual({ t: 'hello', pages: 3, place: { ...place, page: 2 } });
    expect(readPageMessage(msg('place', { ...place, inner: [{ path: 'main', x: 0, y: 9 }], rect }), N))
      .toEqual({ t: 'place', pages: 0, rect, place: { ...place, inner: [{ path: 'main', x: 0, y: 9 }] } });
    expect(readPageMessage(msg('select', spot), N)).toEqual({ t: 'select', spot });
    expect(readPageMessage(msg('select', { text: '' }), N)).toEqual({ t: 'select', spot: null });
    expect(readPageMessage(msg('select', { ...spot, one: true }), N)).toEqual({ t: 'select', spot, one: true });
    expect(readPageMessage(msg('block', { ...spot, page: 4 }), N)).toEqual({ t: 'block', spot: { ...spot, page: 4 } });
    expect(readPageMessage(msg('mark', { id: 'c-1', rect }), N)).toEqual({ t: 'mark', id: 'c-1', rect });
    expect(readPageMessage(msg('esc'), N)).toEqual({ t: 'esc' });
    expect(readPageMessage(msg('gone'), N)).toEqual({ t: 'gone' });
    expect(readPageMessage(msg('failed', { why: 'script', text: 'TypeError: x' }), N)).toEqual({ t: 'failed', why: 'script', text: 'TypeError: x' });
  });

  it.each([
    ['another load', { ...msg('esc'), n: 'zzz' }], ['no number', { swarmCanvas: 1, t: 'esc' }], ['no name', { n: N, t: 'esc' }],
    ['a string', 'esc'], ['null', null], ['an array', [msg('esc')]], ['an unknown kind', msg('send', { text: 'x' })],
    ['a text too long', msg('block', { ...spot, text: 'x'.repeat(4001) })], ['a path too long', msg('block', { ...spot, path: 'x'.repeat(2001) })],
    ['a text that is no string', msg('block', { ...spot, text: { toString: () => 'x' } })],
    ['no rect', msg('block', { text: 'a', path: 'b' })], ['a rect of three', msg('block', { ...spot, rect: [1, 2, 3] })],
    ['a rect of NaN', msg('block', { ...spot, rect: [NaN, 0, 0, 0] })], ['a rect of infinity', msg('block', { ...spot, rect: [Infinity, 0, 0, 0] })],
    ['a failure of another load', { ...msg('failed', { why: 'script', text: 'x' }), n: 'zzz' }], ['a failure of no known kind', msg('failed', { why: 'install', text: 'x' })],
    ['a failure without a text', msg('failed', { why: 'script' })], ['a failure with too long a text', msg('failed', { why: 'script', text: 'x'.repeat(301) })],
    ['a mark id too long', msg('mark', { id: 'x'.repeat(65), rect })], ['a scroll that is no number', msg('place', { ...place, y: '9' })],
  ])('drops %s', (_n, m) => { expect(readPageMessage(m, N)).toBeNull(); });

  it('words to change: a place, bounded; one that is no place is none, the block stays', () => {
    const node = { path: 'body > p', nth: 0, text: 'hello', alone: true, before: 'a', after: 'b', lines: false, select: [1, 3] };
    expect(readPageMessage(msg('edit', { ...spot, node: { ...node, html: '<b>', write: 'x' }, word: 'ell' }), N)).toEqual({ t: 'edit', spot, node, word: 'ell' });
    expect(readPageMessage(msg('edit', { text: '' }), N)).toEqual({ t: 'edit', spot: null, node: null, word: '' });
    expect(readPageMessage(msg('edit', { node }), N)).toBeNull();
    for (const bad of [null, 'x', [], { ...node, path: '' }, { ...node, path: 7 }, { ...node, nth: -1 }, { ...node, nth: 0.5 }, { ...node, text: 'x'.repeat(20_001) },
      { ...node, before: 'x'.repeat(1001) }, { ...node, after: undefined }]) {
      expect(readPageMessage(msg('edit', { ...spot, node: bad }), N)).toEqual({ t: 'edit', spot, node: null, word: '' });
    }
    for (const [select, want] of [[[5, 2], [5, 5]], [['1', NaN], [0, 0]], [undefined, [0, 0]], [[-1, 1e9], [0, 0]]]) {
      expect(readPageMessage(msg('edit', { ...spot, node: { ...node, select } }), N)).toMatchObject({ node: { select: want } });
    }
  });

  it('keeps only the fields it knows, and as many inner scrollers as it handles', () => {
    expect(readPageMessage(msg('block', { ...spot, id: 'c-1', send: true, html: '<b>' }), N)).toEqual({ t: 'block', spot });
    const many = Array.from({ length: 50 }, () => ({ path: 'a', x: 1, y: 1, extra: 1 }));
    const got = readPageMessage(msg('place', { ...place, inner: many }), N) as { place: { inner: object[] } };
    expect(got.place.inner).toHaveLength(8);
    expect(got.place.inner[0]).toEqual({ path: 'a', x: 1, y: 1 });
  });

  it('the words of a failure are one line of text, and nothing else of the message is kept', () => {
    expect(readPageMessage(msg('failed', { why: 'refused', text: ' a\n\u0000## b\u2028\ud83d', html: '<b>', open: true }), N)).toEqual({ t: 'failed', why: 'refused', text: 'a ## b \ufffd' });
    // what the person cannot see is not told to the agent either
    expect(readPageMessage(msg('failed', { why: 'script', text: 'a\u{e0041}\u{e0042}\u202e\u200b\ufe0f\u{e0100}b' }), N)).toMatchObject({ text: 'ab' });
  });

  it('half a character becomes one that can be stored', () => {
    expect(readPageMessage(msg('block', { ...spot, text: 'a\ud83db', path: 'p\ude00' }), N)).toMatchObject({ spot: { text: 'a\ufffdb', path: 'p\ufffd' } });
  });

  it.each([['#a b'], ['javascript:alert(1)'], ['?x=1'], ['#a\n'], [`#${'a'.repeat(500)}`], ['#'], [7]])(
    'a hash that is no plain fragment is none: %j', (hash) => {
      expect(readPageMessage(msg('place', { ...place, hash }), N)).toMatchObject({ place: { hash: '' } });
    });

  it('a page number out of bounds is none', () => {
    for (const page of [0, -1, 1.5, 1e9, '2']) {
      const got = readPageMessage(msg('place', { ...place, page, pages: page }), N) as { pages: number; place: object };
      expect(got.pages).toBe(0);
      expect(got.place).not.toHaveProperty('page');
    }
  });
});

it('every load has a number of its own, which the backend and the script accept', () => {
  const some = new Set(Array.from({ length: 50 }, pageNonce));
  expect(some.size).toBe(50);
  for (const n of some) expect(n).toMatch(/^[A-Za-z0-9]{8,64}$/);
});

it('the page script takes no name twice: a number that takes a function\'s name breaks the page only when it runs', () => {
  const lint = (code: string) => new Linter().verify(code, [{ languageOptions: { sourceType: 'script' }, rules: { 'no-redeclare': 'error', 'no-func-assign': 'error' } }]).map((m) => m.message);
  expect(lint('(function () { var near = 0; function near() {} })();')).toHaveLength(1);
  for (const name of ['page.js', 'load.js']) expect(lint(readFileSync(`../backend/templates/canvas/${name}`, 'utf8')), name).toEqual([]);
});
