/**
 * What a long Markdown document is on the clipboard: made of its blocks while it is read, it has to
 * be what the send-out menu makes of the same text in one go (`markdownCopy`), and its text what a
 * browser copies of a short one.
 *
 * Methodology: the same text through both, compared as pages. The browser's text of the short
 * document below was taken from WebKit and Chromium (they agree).
 */
import { afterEach, describe, expect, it } from 'vitest';
import { blockHtml, htmlOf, textOfHtml, tidy, withBoxes } from '../blockHtml';
import { LIMITS, MarkdownDocument } from '../markdownDocument';
import { markdownCopy } from '../../../file-viewer/utils/formattedCopy';

const read = (text: string, from?: MarkdownDocument) => new MarkdownDocument(text, from).readTo();
const formsOf = (html: string) => ({ html: withBoxes(html), text: textOfHtml(html) });
const copy = (text: string) => formsOf(htmlOf(read(text)));
/** A page without the spaces between its elements, which nobody sees. HTML at the top is a block of its own here. */
const page = (html: string) => {
  const body = new DOMParser().parseFromString(html.replace(/<br>\n/g, '<br>'), 'text/html').body;
  const walk = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
  const empty: Node[] = [];
  for (let n = walk.nextNode(); n; n = walk.nextNode()) if (!n.textContent!.trim() && !n.parentElement!.closest('pre, p, h1, h2, h3, code')) empty.push(n);
  empty.forEach((n) => n.parentNode!.removeChild(n));
  body.querySelectorAll(':scope > div').forEach((d) => { if (!d.querySelector('ol')) d.replaceWith(...d.childNodes); });
  body.normalize();
  body.childNodes.forEach((n) => { if (n.nodeType === 3) n.textContent = n.textContent!.trim(); });
  return body.innerHTML.replace(/\s+/g, ' ').replace(/ (<\/?(?:ul|ol|li|p|div)\b)/g, '$1').replace(/> </g, '><').replace(/☑ +/g, '☑ ').replace(/☐ +/g, '☐ ').trim();
};
const whole = (text: string) => page(markdownCopy(text).html);

const KINDS = `# One

A paragraph with **bold**, _it_, ~~gone~~, \`code <b>\`, a [link](https://a.b/x?q=1&r=2 "t"), a [name][Ref One] & a [file](./x.md).
Second line of it, https://auto.example/a_b and me@example.com.

> quoted
> twice
>
> second quoted

- a
- b
  - deeper
    1. and deeper
    2. more
  - again

    loose there
- [x] done
- [ ] open

3. three
4. four

* loose

* list

  second paragraph

  \`\`\`
  in it
  \`\`\`

| a | b | c |
| --- | --: | :-: |
| 1 | 2 | 3 |
| one **bold** | |

\`\`\`js
const a = 1;

  if (a < 2) b();
\`\`\`

***

Line one\\
line two

<div>html</div>

$$
x^2 < y
$$

A note[^1] and one more[^two], [^1] again, [one in a link[^two]][ref one]. ![a chart](./chart.png) ![one][pic] 中文，标点。 [bad](javascript:alert(1)) [odd](https://a.b/%20é"q)

### Last

End.

[ref one]: https://example.com/note "The note"
[pic]: https://example.com/p.png

[^1]: First note.

[^two]: Second *note* with a [name][ref one].
`;

afterEach(() => { Object.assign(LIMITS, WAS); });
const WAS = { ...LIMITS };

describe('the formatted form', () => {
  it('is what the whole text gives, wherever it is cut to be read', () => {
    const is = whole(KINDS);
    for (const part of [40, 170, 700, 8000]) {
      Object.assign(LIMITS, { part, firstPart: part });
      expect(page(copy(KINDS).html), `parts of ${part}`).toBe(is);
    }
  });

  it('is the same after an edit that gives a link another address and makes a list a loose one', () => {
    const now = KINDS.replace('example.com/note', 'example.com/other').replace('3. three\n4. four', '3. three\n\n4. four').replace('# One', '# One\n\nNew.');
    expect(page(formsOf(htmlOf(read(now, read(KINDS)))).html)).toBe(whole(now));
  });

  it('puts the parts of a long table, list, paragraph and code together again', () => {
    Object.assign(LIMITS, { part: 300, firstPart: 300, longBlock: 600, longTable: 500, cutTo: 250, plainFrom: 2000 });
    const text = `| n | v |\n|---|--:|\n${Array.from({ length: 90 }, (_, i) => `| row ${i} | ${i} |`).join('\n')}\n\n${Array.from({ length: 90 }, (_, i) => `${i + 1}. entry ${i}`).join('\n')}\n\n`
      + `${Array.from({ length: 90 }, (_, i) => `line ${i} of **one** paragraph`).join('\n')}\n\n\`\`\`\n${Array.from({ length: 200 }, (_, i) => `code <${i}>  x`).join('\n')}\n\`\`\`\n\nEnd.\n`;
    const doc = read(text);
    expect(doc.blocks.filter((b) => b.wentOn).length).toBeGreaterThan(8);
    const html = htmlOf(doc);
    expect(html.match(/<table|<ol|<p>|<pre>/g)).toEqual(['<table', '<ol', '<p>', '<pre>', '<p>']);
    expect(page(html)).toBe(whole(text));
  });

  it('a line that is not read is its own source, in one paragraph', () => {
    const text = `Before.\n\n${'a <b> & '.repeat(6000)}\n\nAfter.\n`;
    expect(new DOMParser().parseFromString(htmlOf(read(text)), 'text/html').body.children).toHaveLength(3);
    expect(formsOf(htmlOf(read(text))).text.replace(/\s+/g, ' ')).toBe(text.replace(/\s+/g, ' ').trim());
  });

  it('carries nothing that runs, loads or was put in as a mark', () => {
    const { html } = copy('<script>alert(1)</script>\n\n[a](javascript:x) [b](https://x.y/"onclick="z) \u0001ref\u0002x\u0003 <img src=x onerror=y>\n\n![p](https://evil.example/p.png)\n\n[ref]: javascript:y\n\n[c][ref]\n');
    const body = new DOMParser().parseFromString(html, 'text/html').body;
    expect(body.querySelector('script, img, [onclick], [onerror]')).toBeNull();
    expect([...body.querySelectorAll('a')].map((a) => a.getAttribute('href'))).toEqual(['https://x.y/%22onclick=%22z']);
    // eslint-disable-next-line no-control-regex
    expect(html).not.toMatch(/[\u0000-\u0008]/);
  });
});

describe('names, which are the document\'s own words', () => {
  const EVIL = '<img src=https://evil.example/p.png onerror=alert(1)>';
  const none = (html: string) => {
    const body = new DOMParser().parseFromString(html, 'text/html').body;
    expect(body.querySelector('img, script, [onerror]'), html).toBeNull();
    for (const a of body.querySelectorAll('a')) expect(a.getAttribute('href')).toMatch(/^https:\/\/ok\.example/);
    // eslint-disable-next-line no-control-regex
    expect(html).not.toMatch(/[\u0001-\u0007\u000e\u000f]/);
  };

  it('never come out as HTML, whatever is in them', () => {
    for (const mark of ['', '\u0001', '\u0002', '\u0003', '\u0004', '\u0005', '%3c.', '\ud800', '画']) {
      for (const name of [`${mark}${EVIL}`, `a${mark}${EVIL}${mark}`, `a${mark}<script>alert(1)</script>`]) {
        const linked = copy(`x [words][${name}] y\n\n[${name}]: https://ok.example\n`).html;
        none(linked);
        expect(linked).toContain('<a href="https://ok.example">words</a>');
      }
      const note = `${mark}<img/src=https://evil.example/p.png>`;
      const noted = copy(`x[^${note}] and [in a link[^${note}]][ref]\n\n[ref]: https://ok.example\n\n[^${note}]: Said.\n`).html;
      none(noted);
      expect(noted).toMatch(/^<p>x<sup>1<\/sup> and <a href="https:\/\/ok\.example">in a link<sup>1<\/sup><\/a><\/p>/);
    }
  });

  it('are found as they are written: with a backslash, a letter by its code, a bracket', () => {
    for (const name of ['a\\_b', 'a&amp;b', 'a\\]b', 'ÉAß']) {
      const text = `A [x][${name}] and[^${name}].\n\n[${name}]: https://ok.example\n\n[^${name}]: Real words.\n`;
      expect(page(copy(text).html), name).toBe(whole(text));
      expect(copy(text).html).toContain('<a href="https://ok.example">x</a> and<sup>1</sup>');
      // its address taken away by an edit: no mark is left
      none(formsOf(htmlOf(read(`A [x][${name}] and.\n`, read(text)))).html);
    }
  });

  it('take no time, though they are made to', () => {
    const text = `${`x[^\u0005${'\u0001'.repeat(900)}] `.repeat(60)}\n\n[^\u0005${'\u0001'.repeat(900)}]: Said.\n`;
    const doc = read(text);
    const from = performance.now();
    htmlOf(doc);
    tidy(`<p>${'\n'.repeat(60_000)}x</p>`);
    blockHtml({ type: 'text', value: `a${' '.repeat(60_000)}b\nc` }, () => '');
    expect(performance.now() - from).toBeLessThan(500); // (it was 6 s and more)
  });
});

it('a footnote that is given in a quote has all its lines', () => {
  const doc = read('A[^1]\n\n> [^1]: First line.\n> Second line.\n');
  expect(doc.blocks.at(-1)!.shown).toContain('First line.');
  expect(textOfHtml(htmlOf(doc))).toMatch(/Footnotes\nFirst line\.\nSecond line\. ↩$/);
  const deep = 'A[^1]\n\n> > [^1]: First line.\n> > Second line.\n> >\n> >     Third.\n';
  expect(page(copy(deep).html).replace(/<blockquote>.*<\/blockquote>/, '')).toBe(whole(deep).replace(/<blockquote>.*<\/blockquote>/, ''));
});

it('a part of the page is taken without its line ends, and cannot tick a box', () => {
  expect(tidy('<ul>\n<li>a\u000e <b>b</b> <i>c</i><br>\nd</li>\n</ul>\n<pre><code>x\n</code>\n</pre>')).toBe('<ul><li>a <b>b</b> <i>c</i><br>d</li></ul><pre><code>x\n</code>\n</pre>');
});

it('the text is what a browser copies of a short document', () => {
  const short = '# One\n\nA paragraph with **bold**.\nSecond line of it.\n\n> quoted\n> twice\n>\n> second quoted\n\n- a\n- b\n  - deeper\n    1. and deeper\n- [x] done\n- [ ] open\n\n3. three\n4. four\n\n- loose\n\n- list\n\n  second paragraph\n\n'
    + '| a | b |\n| --- | --: |\n| 1 | 2 |\n| one **bold** | |\n\n```js\nconst a = 1;\n\n  if (a < 2) b();\n```\n\n***\n\nLine one\\\nline two\n\n<div>html</div>\n\nA note[^1] & more. ![a chart](./chart.png) 中文，标点。\n\n### Last\n\nEnd.\n\n[^1]: First note.\n';
  // (but for what the code's own bar says: its language and "Copy")
  expect(copy(short).text).toBe('One\nA paragraph with bold.\nSecond line of it.\n\nquoted\ntwice\n\nsecond quoted\n\na\nb\ndeeper\nand deeper\n done\n open\nthree\nfour\nloose\n\nlist\n\nsecond paragraph\n\na\tb\n1\t2\none bold\t\nconst a = 1;\n\n  if (a < 2) b();\n'
    + 'Line one\nline two\n\n<div>html</div>\nA note1 & more. a chart 中文，标点。\n\nLast\nEnd.\n\nFootnotes\nFirst note. ↩');
});
