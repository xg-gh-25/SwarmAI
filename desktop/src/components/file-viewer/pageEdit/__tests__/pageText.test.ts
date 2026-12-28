/**
 * pageText — from what a page points at to the words' place in the file, and back into it.
 *
 * Methodology: the page's own script (templates/canvas/page.js) runs in a frame of jsdom on a
 * page that was parsed from the same source, is asked what is selected (the app's `edit`), and
 * what it says goes through the app's reader into `findText`. So both sides must agree. What a
 * script of the page would do is done to the frame's document by hand. A double click needs a
 * real browser: the Feature Map walk canvas-edit-page-words.
 *
 * Questions: do only the words' own characters change, with a BOM, line ends of every kind,
 * entities, broken markup (that the backend reads and writes those bytes as they are:
 * backend/tests/test_workspace_save_revision.py); is a string inside a script, a comment, an attribute never found; is text a
 * script drew, changed, moved or copied refused; are the same words in two places told apart;
 * is what is typed always text; does an undo have what it needs?
 */
import { readFileSync } from 'node:fs';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { readPageMessage, type PageNode } from '../../htmlPage';
import { findText, withText, type FoundText } from '../pageText';

const N = 'abcdef0123';
const SCRIPT = readFileSync('../backend/templates/canvas/page.js', 'utf8');
const escape = (s: string) => s.replace(/[^a-zA-Z0-9_\-\u0080-\uffff]|^\d/g, (c) => (/\d/.test(c) ? `\\3${c} ` : `\\${c}`));

beforeAll(() => { if (!globalThis.CSS?.escape) vi.stubGlobal('CSS', { escape }); });
afterEach(() => { document.body.replaceChildren(); vi.restoreAllMocks(); });

/** The page with its script running. `ask`: what it answers to the app's `edit`. */
function run(source: string, change?: (doc: Document) => void) {
  const frame = document.createElement('iframe');
  document.body.append(frame);
  const win = frame.contentWindow as Window & typeof globalThis;
  const doc = win.document;
  const parsed = new DOMParser().parseFromString(source.replace(/^\ufeff/, ''), 'text/html');
  doc.replaceChild(doc.importNode(parsed.documentElement, true), doc.documentElement);
  change?.(doc);
  const tag = doc.createElement('script');
  tag.setAttribute('data-app', 'http://app');
  Object.defineProperty(doc, 'currentScript', { value: tag, configurable: true });
  Object.assign(win, { CSS: { escape } });
  win.Range.prototype.getBoundingClientRect = () => ({ left: 0, top: 0, right: 9, bottom: 9, width: 9, height: 9 }) as DOMRect;
  const said: unknown[] = [];
  vi.spyOn(win.parent, 'postMessage').mockImplementation(((m: unknown) => { said.push(m); }) as never);
  win.Function('location', SCRIPT)({ search: `?path=a&canvas=${N}`, origin: 'http://page', ancestorOrigins: ['http://app'], hash: '' });
  const ask = () => {
    said.length = 0;
    win.dispatchEvent(new win.MessageEvent('message', { data: { swarmCanvas: 1, n: N, t: 'edit' }, source: win.parent }));
    const m = readPageMessage(said.find((s) => (s as { t: string }).t === 'edit'), N);
    return m?.t === 'edit' ? m : null;
  };
  return { win, doc, ask };
}
/** What the page says when *words* are selected in it (the *k*th text that has them), after
 *  *change* was done to it. */
function claim(source: string, words: string, { k = 0, change }: { k?: number; change?: (doc: Document) => void } = {}): PageNode | null {
  const { win, doc, ask } = run(source, change);
  const walk = doc.createTreeWalker(doc, 4);
  let left = k;
  for (let n = walk.nextNode() as Text | null; n; n = walk.nextNode() as Text | null) {
    const at = n.data.indexOf(words);
    if (at < 0 || /^(SCRIPT|STYLE)$/.test(n.parentElement!.tagName) || left-- > 0) continue;
    const r = doc.createRange();
    r.setStart(n, at);
    r.setEnd(n, at + words.length);
    win.getSelection()!.removeAllRanges();
    win.getSelection()!.addRange(r);
    return ask()?.node ?? null;
  }
  throw new Error(`not in the page: ${words}`);
}
function find(source: string, words: string, how?: Parameters<typeof claim>[2]): FoundText {
  const found = findText(source, claim(source, words, how)!);
  if (typeof found === 'string') throw new Error(found);
  return found;
}
const refused = (source: string, words: string, how?: Parameters<typeof claim>[2]) => {
  const node = claim(source, words, how);
  const found = node && findText(source, node);
  return typeof found === 'string' ? found : found && `opens: ${found.shown}`;
};
const change = (source: string, words: string, from: string, to: string, how?: Parameters<typeof claim>[2]) => {
  const found = find(source, words, how);
  expect(found.shown).toContain(from);
  return withText(found, found.shown.replace(from, () => to));
};

describe('only the words change', () => {
  const PAGE = '\ufeff<!DOCTYPE html>\n<html><HEAD><title>Revenue</title><style>p{content:"twelve"}</style></head>\n<body class=x data-t="twelve percent">\n'
    + '<!-- twelve percent --><p  id=lead >\n   Revenue &amp; costs grew by\n   twelve&nbsp;percent &mdash; more than\tplanned.\n</P>\n<p>R&D <b>stays</b>, &copy 2024</p>\n'
    + '<script>var s = "twelve percent"; if (1 < 2 && s) {}</script>\n</body></html>\n';

  it('of a file with a BOM, entities, odd markup and the same words in a script, a comment and an attribute', () => {
    const found = find(PAGE, 'twelve');
    expect(found.shown).toBe('Revenue & costs grew by twelve\u00a0percent \u2014 more than planned.');
    expect(withText(found, found.shown.replace('twelve', 'ten'))).toBe(PAGE.replace('twelve&nbsp;percent', 'ten&nbsp;percent'));
    // nothing typed, nothing changed
    expect(withText(found, found.shown)).toBe(PAGE);
  });

  it('a block with bold in it: the part that was pointed at, and only that', () => {
    expect(find(PAGE, 'stays').shown).toBe('stays');
    expect(change(PAGE, 'stays', 'stays', 'grows')).toBe(PAGE.replace('stays', 'grows'));
    expect(find(PAGE, 'R&D').shown).toBe('R&D');
    // an entity without its semicolon, beside the bold
    expect(find(PAGE, '2024').shown).toBe(', \u00a9 2024');
    expect(find(withText(find(PAGE, '2024'), ', \u00a9 2025'), '2025').shown).toBe(', \u00a9 2025');
  });

  it('white space at the ends of the text stays, also when the words go', () => {
    const page = '<p>one <b> two </b> three</p>';
    expect(change(page, 'one', 'one', '1')).toBe('<p>1 <b> two </b> three</p>');
    expect(change(page, 'two', 'two', '')).toBe('<p>one <b>  </b> three</p>');
  });

  it('the mark at the start of a file is no text of the page', () => {
    const page = '\ufeff<!doctype html><body>Loose <b>words</b></body>';
    expect(change(page, 'Loose', 'Loose', 'Free')).toBe(page.replace('Loose', 'Free'));
  });

  it('a pre keeps its lines, and takes new ones; elsewhere a line break is a space', () => {
    const page = '<pre>\n  a &lt; b\n\tc</pre><p>x</p>';
    const node = { ...claim(page, 'a <')!, lines: true };          // jsdom has no style sheet for pre
    const found = findText(page, node) as FoundText;
    expect(found.shown).toBe('a < b\n\tc');
    expect(withText(found, 'a < b\n\td\ne')).toBe('<pre>\n  a &lt; b\n\td\ne</pre><p>x</p>');
    expect(change(page, 'x', 'x', 'x\r\ny')).toBe(page.replace('x', 'x y'));
  });

  it('line ends are the file\'s, each its own, and a new line gets one of them', () => {
    const page = '<p>one\r\n two\n three</p>\r\n<pre>a\r\nb</pre>\n';
    expect(change(page, 'one', 'one two', '1')).toBe('<p>1\n three</p>\r\n<pre>a\r\nb</pre>\n');
    const pre = findText(page, { ...claim(page, 'a')!, lines: true }) as FoundText;
    expect(pre.shown).toBe('a\nb');
    expect(withText(pre, 'a\nb\nc')).toBe(page.replace('b</pre>', 'b\r\nc</pre>'));
    // what stays keeps its own source over a line end too
    const dash = '<meta charset="utf-8"><pre>a &mdash;\r\nb</pre>';
    expect(withText(findText(dash, { ...claim(dash, 'a')!, lines: true }) as FoundText, 'a \u2014\nc')).toBe(dash.replace('b</pre>', 'c</pre>'));
  });

  it('the double-clicked word is said as its place in what shows', () => {
    const node = claim(PAGE, 'twelve')!;
    expect(find(PAGE, 'twelve').shown.slice(...node.select)).toBe('twelve');
  });

  it('a page of a deck: the words on that page, though every page has them', () => {
    const slide = (n: number) => `<section class="slide"><h2>Slide ${n}</h2><p>Confidential</p></section>`;
    const deck = `<body><div class="slides">${[1, 2, 3].map(slide).join('')}</div></body>`;
    expect(change(deck, 'Confidential', 'Confidential', 'Draft', { k: 1 })).toBe(deck.replace(slide(2), slide(2).replace('Confidential', 'Draft')));
    const named = '<deck-stage><section data-slide-id="a"><p>Same</p></section><section data-slide-id="b"><p>Same</p></section></deck-stage>';
    expect(change(named, 'Same', 'Same', 'Other', { k: 1 })).toBe(named.replace(/Same(?=<\/p><\/section><\/deck)/, 'Other'));
  });
});

describe('what the page says is chosen', () => {
  const PAGE = '<body><p tabindex="0">Grew by <b>twelve</b> percent</p><div tabindex="0"><p>Inner</p></div><button>Press</button></body>';
  const texts = (ask: () => { node: PageNode | null } | null, n: number) => Array.from({ length: n }, () => ask()?.node?.text ?? null);

  it('a block that has the focus: its texts one after another, asked again; not a control, not a box round blocks', () => {
    const { win, doc, ask } = run(PAGE);
    win.Element.prototype.checkVisibility = () => true;
    expect(texts(ask, 1)).toEqual([null]);
    doc.querySelector('p')!.focus();
    expect(texts(ask, 4)).toEqual(['Grew by ', 'twelve', ' percent', 'Grew by ']);
    const other = run(PAGE);
    other.win.Element.prototype.checkVisibility = () => true;
    other.doc.querySelector('div')!.focus();
    expect(texts(other.ask, 1)).toEqual([null]);
    const third = run(PAGE);
    third.win.Element.prototype.checkVisibility = () => true;
    third.doc.querySelector('button')!.focus();
    expect(texts(third.ask, 1)).toEqual([null]);
  });

  it('a selection over several texts names none; one that only touches the next one does, with its word', () => {
    const { win, doc, ask } = run(PAGE);
    const [first, bold] = [doc.querySelector('p')!.firstChild!, doc.querySelector('b')!.firstChild!];
    const select = (from: Node, a: number, to: Node, b: number) => { const r = doc.createRange(); r.setStart(from, a); r.setEnd(to, b); win.getSelection()!.removeAllRanges(); win.getSelection()!.addRange(r); };
    select(first, 5, bold, 3);
    expect(ask()?.node).toBeNull();
    select(first, 0, bold, 0);
    expect(ask()).toMatchObject({ node: { text: 'Grew by ' }, word: 'Grew by' });
  });
});

describe('what is typed is text', () => {
  it.each([
    ['<b>bold</b> & more', '&lt;b&gt;bold&lt;/b&gt; &amp; more'], ['a\u00a0b', 'a&nbsp;b'], ['</p><script>x()</script>', '&lt;/p&gt;&lt;script&gt;x()&lt;/script&gt;'],
    ['&amp;', '&amp;amp;'], ['\ud83d half \0', '\ufffd half '], ['收入 😀', '收入 😀'],
  ])('%j', (typed, source) => {
    const page = (words: string) => `<meta charset="utf-8"><p>${words}</p>`;
    expect(change(page('old'), 'old', 'old', typed)).toBe(page(source));
  });

  it('it does not become markup with what stays beside it', () => {
    const says = (page: string) => new DOMParser().parseFromString(page, 'text/html').body;
    for (const [page, words, typed] of [['<p>R&D</p>', 'R&', 'R&copy;'], ['<p>a < b</p>', 'a <', 'a <b>'], ['<p>x &lt y</p>', 'x <', 'x <!-- y']] as const) {
      const body = says(withText(find(page, words), typed));
      expect(body.textContent).toBe(typed);
      expect(body.querySelectorAll('*')).toHaveLength(1);
    }
  });

  it('a page that says it is in another encoding gets characters any encoding has', () => {
    for (const meta of ['<meta charset="windows-1252">', '<meta http-equiv="Content-Type" content="text/html; charset=iso-8859-1">']) {
      expect(change(`<head>${meta}</head><p>cafe</p>`, 'cafe', 'cafe', 'café 😀')).toBe(`<head>${meta}</head><p>caf&#xe9; &#x1f600;</p>`);
    }
    // none named, and nothing in it that tells: it may be opened as anything
    expect(change('<p>cafe</p>', 'cafe', 'cafe', 'café')).toBe('<p>caf&#xe9;</p>');
    expect(change('<p>cafe</p><p>é</p>', 'cafe', 'cafe', 'café')).toBe('<p>café</p><p>é</p>');
    expect(change('<head><meta charset="UTF-8"></head><p>cafe</p>', 'cafe', 'cafe', 'café')).toContain('<p>café</p>');
  });
});

describe('no box when the place is not certain', () => {
  const PAGE = '<body><h1>Report</h1><p>First words.</p><div id="out"></div><script>out.textContent = "Drawn words."</script></body>';
  const add = (doc: Document, where: InsertPosition, at: string, html: string) => doc.querySelector(at)!.insertAdjacentHTML(where, html);

  it('text a script drew, though the source has the string once', () => {
    expect(refused(PAGE, 'Drawn', { k: 0, change: (d) => { d.querySelector('script')!.remove(); d.querySelector('#out')!.textContent = 'Drawn words.'; } })).toBe('drawn');
    expect(refused(PAGE, 'More', { change: (d) => add(d, 'beforeend', 'body', '<p>More words.</p>') })).toBe('drawn');
  });
  it('text a script changed', () => {
    expect(refused(PAGE, '1st', { change: (d) => { d.querySelector('p')!.textContent = '1st words.'; } })).toBe('drawn');
  });
  it('what a script added elsewhere takes nothing away', () => {
    expect(change(PAGE, 'First', 'First', '1st', { change: (d) => add(d, 'beforeend', 'body', '<p>More words.</p>') })).toBe(PAGE.replace('First', '1st'));
  });
  it('a copy a script put in the place of the original', () => {
    const page = '<body><p>Total</p><p>Rest</p></body>';
    expect(refused(page, 'Total', { change: (d) => add(d, 'afterbegin', 'body', '<p>Total</p>') })).toBe('unsure');
  });
  it('a table a script sorted: the same number in another row is not it', () => {
    const row = (n: string) => `<tr><td>${n}</td><td>10%</td></tr>`;
    const page = `<table><tbody>${row('A')}${row('B')}</tbody></table>`;
    const sort = (d: Document) => { const b = d.querySelector('tbody')!; b.prepend(b.rows[1]); };
    expect(refused(page, '10%', { change: sort })).toBe('unsure');
    expect(change(page, '10%', '10%', '12%', { k: 1 })).toBe(page.replace(row('B'), row('B').replace('10%', '12%')));
  });
  it('a node whose source has a stray tag in it, or that two pieces were put together to', () => {
    expect(refused('<p>one</i> two</p>', 'one')).toBe('unsure');
    // a browser takes both texts out of the table, as one (jsdom puts them elsewhere)
    const both = { path: 'body', nth: 0, text: 'onetwo', alone: true, before: '', after: '', lines: false, select: [0, 0] as [number, number] };
    expect(findText('<table>one<tr><td>x</td></tr>two</table>', both)).toBe('unsure');
  });
  it('a claim that is none: another path, another text of the element, the script itself', () => {
    const node = claim(PAGE, 'First')!;
    expect(typeof findText(PAGE, node)).toBe('object');
    for (const forged of [{ path: 'body > script:nth-of-type(1)', text: 'out.textContent = "Drawn words."' }, { path: 'html' }, { path: '*' }, { nth: 1 }, { text: 'Other' }, { path: 'body > h1:nth-of-type(1)' }]) {
      expect(findText(PAGE, { ...node, ...forged })).toBe('drawn');
    }
  });
  it('a very long run of spaces is refused at once, not walked through again and again', () => {
    const node = { ...claim('<p>a b</p>', 'a b')!, lines: true };
    const before = performance.now();
    expect(findText(`<p>a${' '.repeat(400_000)}b</p>`, node)).toBe('unsure');
    expect(typeof findText(`<p>a${' '.repeat(19_000)}b</p>`, node)).toBe('object');
    expect(performance.now() - before).toBeLessThan(400);
  });
  it('the same words in many places with a great deal of nothing between them are compared without reading it again', () => {
    const cell = `<i>0</i>${'<b> </b>'.repeat(20)}`;
    const page = `<p>a</p>${cell.repeat(1900)}`;
    const node = { path: 'body > i:nth-of-type(1)', nth: 0, text: '0', alone: false, before: 'a', after: '0'.repeat(1000), lines: false, select: [0, 0] as [number, number] };
    const reads = vi.spyOn(String.prototype, 'toLowerCase');       // one for each text, and a few for the page
    expect(typeof findText(page, node)).toBe('object');
    expect(reads.mock.calls.length).toBeLessThan(3 * 1900 * 21);
  });
  it('a page past the limit', () => {
    expect(findText(`<p>one</p>${' '.repeat(5_000_001)}`, claim('<p>one</p>', 'one')!)).toBe('tooLarge');
  });
});
