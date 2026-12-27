/**
 * pageCompare — two versions of a page: which parts changed, and what became of the place of a
 * comment.
 *
 * Methodology: the pure functions on small pages. What the page's own script does with the
 * parts is checked in real browsers.
 *
 * Questions: does something put before an element make it "changed" (no); an element that says
 * something else, is gone, or was drawn by a script; is a style that changed elsewhere never
 * told as "no visible change"; is a hostile page only read; is one past a limit given up?
 */
import { describe, it, expect, vi } from 'vitest';
import { comparePages, pageChanges } from '../pageCompare';

const elementOutcome = (before: string, now: string, path: string, quote: string) => comparePages(before, now).outcome(path, quote);

const page = (body: string, head = '') => `<!doctype html><html><head>${head}</head><body>${body}</body></html>`;
const P = '<h1>Report</h1><p>Revenue <b>grew</b>.</p><p>Costs fell.</p>';

describe('what became of an element', () => {
  const at = (now: string, path = 'body > p:nth-of-type(1)', quote = 'Revenue grew.', before = P) => elementOutcome(page(before), page(now), path, quote);
  it.each([
    ['the text of a part of it differs', P.replace('grew', 'doubled'), 'changed'],
    ['nothing differs', P, 'unchanged'],
    ['only something else differs', P.replace('fell', 'rose'), 'unchanged'],
    ['a part was put before it', `<p>New first.</p>${P}`, 'unchanged'],
    ['it is gone', P.replace('<p>Revenue <b>grew</b>.</p>', ''), 'changed'],
    ['its own look is another', P.replace('<b>', '<b style="color:red">'), 'changed'],
    ['it is another kind of element now', P.replace('<p>Revenue <b>grew</b>.</p>', '<h2>Revenue grew.</h2>'), 'changed'],
  ])('%s', (_n, now, want) => { expect(at(now)).toBe(want); });

  it('one of two alike: the comment\'s own', () => {
    const two = '<p>Same.</p><p>Same.</p>';
    expect(at('<p>Same.</p><p>Other.</p>', 'body > p:nth-of-type(2)', 'Same.', two)).toBe('changed');
    expect(at('<p>Same.</p><p>Same.</p><p>More.</p>', 'body > p:nth-of-type(2)', 'Same.', two)).toBe('unchanged');
  });

  it('what a script drew is not in the source: it cannot be told', () => {
    expect(at(P.replace('fell', 'rose'), '#chart > div:nth-of-type(1)', 'Drawn label')).toBe('unknown');
    expect(at(P.replace('fell', 'rose'), 'body > p:nth-of-type(2)', 'Drawn label')).toBe('unknown');
  });

  it('the place is gone and its words with it: changed; its words are still there: cannot tell', () => {
    expect(at('<div>Something else.</div>', '#gone', 'Revenue grew.')).toBe('changed');
    expect(at('<div>Revenue grew.</div>', '#gone', 'Revenue grew.')).toBe('unknown');
  });

  it('as it was in a page whose styles changed: cannot tell', () => {
    expect(elementOutcome(page(P), page(P, '<style>p{font-size:30px}</style>'), 'body > p:nth-of-type(1)', 'Revenue grew.')).toBe('unknown');
  });

  it('a path that is no selector finds nothing', () => {
    expect(at(P.replace('fell', 'rose'), '>>>', 'x')).toBe('unknown');
  });
});

describe('where the place of a comment is now', () => {
  const at = (now: string, path = 'body > p:nth-of-type(1)') => comparePages(page(P), page(now)).place(path);
  it.each([
    ['it says something else', P.replace('grew', 'doubled'), 'body > p:nth-of-type(1)'],
    ['it moved on', `<p>New.</p>${P}`, 'body > p:nth-of-type(2)'],
    ['another kind of element took its place', P.replace('<p>Revenue <b>grew</b>.</p>', '<h2>Sales</h2>'), 'body > h2:nth-of-type(1)'],
    ['it is gone, and its neighbour stands at its path', P.replace('<p>Revenue <b>grew</b>.</p>', ''), null],
  ])('%s', (_n, now, want) => { expect(at(now)).toBe(want); });
  it('all of a box that is still there; what a script drew cannot be told', () => {
    const box = (w: string) => `<div><p>${w}</p><p>Two</p></div>`;
    expect(comparePages(page(box('a')), page(box('b'))).place('body > div:nth-of-type(1)')).toBe('body > div:nth-of-type(1)');
    expect(at(P.replace('grew', 'x'), '#drawn')).toBeUndefined();
  });
});

describe('the limits', () => {
  // one of the two is past it: parsing so many elements is slow in jsdom
  const both = (make: (w: string) => string) => {
    const [was, is] = [page('<p>one</p>'), make('two')];
    return [pageChanges(was, is).parts.length, comparePages(was, is).outcome('body > p:nth-of-type(1)', '')];
  };
  it.each([
    ['characters', (w: string) => page(`<p>${w}</p>${' '.repeat(5_000_001)}`)],
    ['elements', (w: string) => page(`<p>${w}</p>${'<i></i>'.repeat(150_001)}`)],
  ])('a page past the number of %s is not compared', (_n, make) => { expect(both(make)).toEqual([0, 'unknown']); }, 60_000);

  it('no more parts are told than a page can outline', () => {
    const many = (w: string) => page(Array.from({ length: 400 }, (_, i) => `<p>${w} ${i}</p>`).join(''));
    const { parts, gone } = pageChanges(many('one'), many('two'));
    expect([parts.length, gone.length]).toEqual([300, 300]);
  });

  it('an endless id names nothing, and costs nothing', () => {
    const wrapped = (w: string) => page(`<div id="${'x'.repeat(1_000_000)}">${Array.from({ length: 200 }, (_, i) => `<p>${w} ${i}</p>`).join('')}</div>`);
    const from = performance.now();
    expect(new Set(pageChanges(wrapped('one'), wrapped('two')).parts.map((p) => p.path))).toEqual(new Set(['']));
    expect(performance.now() - from).toBeLessThan(1500);
  });
});

describe('what changed in a page', () => {
  it('names each part by a path and its words, and what is gone with what took its place', () => {
    const got = pageChanges(page(P), page(`<h1>Report</h1><p>Revenue <b>doubled</b>.</p><ul><li>A</li><li id="b">B</li></ul>`));
    expect(got.parts).toEqual([
      { path: 'body > p:nth-of-type(1)', text: 'Revenue doubled.' }, { path: 'body > ul:nth-of-type(1) > li:nth-of-type(1)', text: 'A' }, { path: '#b', text: 'B' }]);
    expect(got.gone).toEqual([{ text: 'Revenue grew.', at: 0 }, { text: 'Costs fell.', at: 1 }]);
  });

  it('a part that is only gone stands in no place', () => {
    expect(pageChanges(page(P), page(P.replace('<p>Costs fell.</p>', '')))).toEqual({ parts: [], gone: [{ text: 'Costs fell.', at: null }] });
  });

  it('another picture is a change; scripts, styles and spaces are none', () => {
    expect(pageChanges(page('<img src="a.png">'), page('<img src="b.png">')).parts).toEqual([{ path: 'body > img:nth-of-type(1)', text: '' }]);
    expect(pageChanges(page(P), page(`${P.replace(/></g, '>\n  <')}<script>var a = 1</script><style>p{}</style>`))).toEqual({ parts: [], gone: [] });
  });

  it('fields named like the element\'s own properties do not lead it astray', () => {
    const page = (words: string) => `<body><form><input name="parentElement"><input name="children"><input name="localName"><input name="textContent"><p>${words}</p></form></body>`;
    const { parts } = pageChanges(page('one'), page('two'));
    expect(parts.map((p) => p.text)).toEqual(['two']);
  });

  it('only reads: nothing of a hostile page runs or loads', () => {
    const run = vi.fn();
    vi.stubGlobal('pwned', run);
    const evil = '<img src=x onerror="pwned()"><script>pwned()</script><svg onload="pwned()"><text>t</text></svg><p>One</p>';
    pageChanges(page(P), page(evil));
    elementOutcome(page(evil), page(`${evil}<p>x</p>`), 'body > p', 'One');
    expect(run).not.toHaveBeenCalled();
    expect(document.querySelector('img, script[src]')).toBeNull();
    vi.unstubAllGlobals();
  });
});
