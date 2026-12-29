/**
 * markdownDocument — a document read in parts has the very blocks the parser finds when it reads
 * all of it at once, wherever the parts are cut, and so has one that was read on after an edit.
 */
import { describe, it, expect } from 'vitest';
import fc from 'fast-check';
import { MarkdownDocument, CUT, type Block } from '../markdownDocument';
import { frontMatterEnd, parse, type TreeNode } from '../../blockEdit/markdownBlocks';

/** Read in parts of *size* characters. */
function read(text: string, size: number, from?: MarkdownDocument) {
  const doc = new MarkdownDocument(text, from);
  for (let i = 0; !doc.done; i++) { if (i > 3000) throw new Error('never read to its end'); doc.step(size); }
  return doc;
}
type N = TreeNode & { spread?: boolean; start?: number | null; ordered?: boolean };
/** The same from one reading of the whole text: each top-level block, an entry at a time for a list. */
function whole(text: string) {
  const lines = (n: N) => {
    const p = n.position!;
    return [p.start.line, p.end.column === 1 && p.end.line > p.start.line ? p.end.line - 1 : p.end.line];
  };
  return ((parse(text).children ?? []) as N[]).flatMap((n) => {
    if (n.type !== 'list') return [{ type: n.type, lines: lines(n) }];
    const entries = n.children as N[];
    const loose = !!n.spread || entries.some((e) => e.spread);
    return entries.map((e, i) => ({ type: 'entry', lines: lines(e), loose, number: n.ordered ? (n.start ?? 1) + i : 0 }));
  });
}
const TYPE: Record<string, string> = { p: 'paragraph', blockquote: 'blockquote', table: 'table', hr: 'thematicBreak', html: 'html' };
const seen = (doc: MarkdownDocument) => doc.blocks.filter((b) => b.kind !== 'notes').map((b) => (b.list
  ? { type: 'entry', lines: [b.from, b.to], loose: b.list.loose, number: b.list.ordered ? b.list.first + b.nth! : 0 }
  : { type: TYPE[b.kind] ?? (/^h\d$/.test(b.kind) ? 'heading' : b.kind), lines: [b.from, b.to] }));
const asSeen = (w: ReturnType<typeof whole>) => w.map((x) => ({
  ...x, type: x.type === 'code' || x.type === 'math' ? 'pre' : /efinition$/.test(x.type) ? '' : x.type,
}));

// the lines Markdown is made of, in any order: what one is depends on the ones round it
const LINES = ['', '', 'words', 'more words', '- entry', '- other', '  - inside', '    deep', '  goes on', '* star', '1. first', '2. second', '1) paren',
  '# Heading', '## Two', '===', '---', '***', '> quote', '> - in it', '```', '```sh', '~~~', '| a | b |', '|---|---|', '| 1 | 2 |', '<div>', '</div>',
  '<!-- note', '-->', '[ref]: https://e.com', '"a title"', '[ref]', '[words][ref]', '[^1]: a note', 'text[^1]', '    [^1]: four', '$$', 'x^2', '\tcode', '-', '- [ ] task', '[^2]: more', '[other]: /o', 'both[^2][^1]', '+ plus', '[two\nlines]: /u'];
const text = fc.array(fc.constantFrom(...LINES), { maxLength: 40 }).map((l) => l.join('\n'));

describe('a document read in parts', () => {
  it('has the blocks it has when it is read at once, wherever it is cut', () => {
    fc.assert(fc.property(text, fc.integer({ min: 1, max: 60 }), (t, size) => {
      expect(seen(read(t, size))).toEqual(asSeen(whole(t)));
    }), { numRuns: 400, seed: 20261228 });
  });

  it('the same with CRLF and behind front matter, which is drawn and not edited', () => {
    const t = '---\r\ntitle: a\r\n---\r\n# T\r\n\r\n- a\r\n- b\r\n\r\n  c\r\n\r\nend';
    const doc = read(t, 3);
    expect(seen(doc)).toEqual(asSeen(whole(t)));
    expect(doc.blocks.filter((b) => b.fixed).every((b) => b.to <= frontMatterEnd(t))).toBe(true);
    expect(doc.blocks.filter((b) => !b.fixed).map((b) => t.slice(b.start, b.end))).toEqual(['# T', '- a', '- b\r\n\r\n  c', 'end']);
  });

  it('the same with every line end there is', () => {
    const ends = fc.array(fc.constantFrom('\n', '\r\n'), { minLength: 1, maxLength: 5 });
    fc.assert(fc.property(text, ends, fc.integer({ min: 1, max: 60 }), (t, e, size) => {
      let i = 0;
      const now = t.replace(/\n/g, () => e[i++ % e.length]);
      expect(seen(read(now, size))).toEqual(asSeen(whole(now)));
    }), { numRuns: 400, seed: 20261228 });
    const empty = '    deep\r\n\r\n-\r\n\r\nwords'; // an entry with nothing in it, under code
    expect(seen(read(empty, 1))).toEqual(asSeen(whole(empty)));
  });

  it('each block is its lines of the text', () => {
    fc.assert(fc.property(text, fc.integer({ min: 1, max: 60 }), (t, size) => {
      const lines = t.split('\n');
      for (const b of read(t, size).blocks) if (b.kind !== 'notes') expect(t.slice(b.start, b.end)).toBe(lines.slice(b.from - 1, b.to).join('\n'));
    }), { numRuns: 150, seed: 20261228 });
  });
});

describe('a block that is long by itself', () => {
  const line = 'words of a log with `code` and **bold** ones';
  const many = (n: number, of: (i: number) => string) => Array.from({ length: n }, (_, i) => of(i)).join('\n');
  const LONG: Record<string, [string, kind: string]> = {
    'a paragraph of thousands of lines': [many(3000, (i) => `${line} ${i}`), 'p'],
    'a quote': [many(3000, (i) => `> ${line} ${i}`), 'blockquote'],
    'a table': [`| a | b |\n|---|---|\n${many(3000, (i) => `| ${line} | ${i} |`)}`, 'table'],
  };
  it.each(Object.entries(LONG))('%s is cut at its lines, and says what it says whole', (_, [t, kind]) => {
    const text = `# T\n\n${t}\n\nend`;
    const doc = read(text, 8000);
    const cut = doc.blocks.slice(1, -1);
    expect(cut.length).toBeGreaterThan(10);
    expect(cut.every((b) => b.kind === kind && b.end - b.start < 12_000)).toBe(true);
    expect(cut.map((b) => !!b.wentOn)).toEqual(cut.map((_x, i) => i > 0));
    // no line is lost or there twice
    expect(cut.map((b) => text.slice(b.start, b.end)).join('\n')).toBe(t);
    cut.slice(1).forEach((b, i) => expect(b.from).toBe(cut[i].to + 1));
    const letters = (x: string) => x.replace(/[\s\0]+/g, '');
    const all = parse(t).children![0];
    const said = (n: TreeNode): string => n.value ?? (n.children ?? []).map(said).join('');
    expect(letters(cut.map((b) => b.shown).join(''))).toBe(letters(said(all)));
    expect(doc.blocks.at(-1)).toMatchObject({ kind: 'p', shown: 'end' });
  });

  it('is cut in the same places after an edit in it', () => {
    for (const [t] of Object.values(LONG)) {
      const text = `# T\n\n${t}\n\nend\n\n${'more\n\n'.repeat(3000)}`;
      const before = read(text, 8000);
      const now = text.replace(/ones(.*) 1500/, 'other words$1 1500');
      expect(now).not.toBe(text);
      const doc = new MarkdownDocument(now, before);
      for (let i = 0; i < 4; i++) doc.step(8000);
      expect(doc.done).toBe(true);
      expect(doc.blocks.map((b) => b.id)).toEqual(before.blocks.map((b) => b.id));
      expect(doc.blocks.filter((b, i) => b.shown !== before.blocks[i].shown)).toHaveLength(1);
    }
  });

  it('code is one block whose end is looked for, not read', () => {
    const inside = many(700, (i) => `const a${i} = [1]; # no heading`);
    const doc = read(`a\n\n\`\`\`js\n${inside}\n\`\`\`\n# After`, 8000);
    expect(doc.blocks.map((b) => b.kind)).toEqual(['p', 'pre', 'h1']);
    expect(doc.blocks[1]).toMatchObject({ shown: inside, from: 3, to: 704 });
  });

  const fence = (body: string) => `\`\`\`js\n${body}\n\`\`\``;
  const code = many(5000, (i) => (i % 9 ? `const a${i} = [1]; # no heading` : ''));
  const long = `{"a":"${'x'.repeat(30_000)}"}`;
  const UNREAD: Record<string, [string, inside?: string]> = {
    'code': [fence(code), code],
    'code with a line that is too long to be read': [fence(`a\n\n${long}\n\nb`), `a\n\n${long}\n\nb`],
    'one such line of code': [fence(long), long],
    'a comment': [`<!-- hidden\n\n# no heading\n\n${code}\n-->`],
    'a comment on one line': [`<!-- ${long} -->`],
    'a formula': [`$$\n${many(5000, (i) => (i % 9 ? `x_{${i}} + y` : ''))}\n$$`],
    'an entry with code in it': [`- entry\n\n  ${fence(code).replace(/\n(?=.)/g, '\n  ')}`],
  };
  it.each(Object.entries(UNREAD))('%s, however long, ends where it ends, and is shown in parts', (_, [t, inside]) => {
    const parts = (text: string) => read(text, 8000).blocks.map(({ kind, from, to, start, end }) => ({ kind, from, to, says: text.slice(start, end) }));
    const lf = `# T\n\n${t}\n\n## After\n\nwords\n`;
    const crlf = lf.replace(/\n/g, '\r\n');
    for (const p of parts(crlf)) if (p.kind !== 'p' || p.says === 'words') expect(crlf.split('\r\n').slice(p.from - 1, p.to).join('\r\n')).toContain(p.says);
    expect(parts(crlf).at(-1)).toEqual(parts(lf).at(-1));
    for (const above of ['# T\n\n', '', '\n\n']) {
      const doc = read(`${above}${t}\n\n## After\n\n- one\n- two\n\n\`\`\`\nx\n\`\`\`\n`, 8000);
      const blocks = doc.blocks.slice(above.includes('#') ? 1 : 0);
      expect(blocks.slice(-4).map((b) => b.kind)).toEqual(['h2', 'ul', 'ul', 'pre']);
      const parts = blocks.slice(0, -4);
      expect(parts.length).toBeGreaterThan(5);
      expect(parts.every((b) => b.plain && b.shown.length <= 12_000)).toBe(true);
      expect(parts.map((b) => !!b.wentOn)).toEqual(parts.map((_x, i) => i > 0));
      const lines = doc.text.split('\n');
      for (const b of parts) if (!b.fixed) expect(doc.text.slice(b.start, b.end)).toBe(lines.slice(b.from - 1, b.to).join('\n'));
      expect([parts[0].start, parts.at(-1)!.end]).toEqual([doc.text.indexOf(t), doc.text.indexOf(t) + t.length]);
      const letters = (x: string) => x.replace(/\s+/g, '');
      expect(letters(parts.map((b) => b.shown).join(''))).toBe(letters(inside ?? t));
    }
  });

  it('is what it was after an edit in the middle of it, and what follows too', () => {
    const t = `# T\n\n${fence(code)}\n\n${'more\n\n'.repeat(3000)}`;
    const before = read(t, 8000);
    const now = t.replace('const a2500 ', 'const other ');
    const doc = read(now, 8000, before);
    const plain = (d: MarkdownDocument) => d.blocks.map(({ kind, shown, from, to, start, end }) => ({ kind, shown, from, to, start, end }));
    expect(plain(doc)).toEqual(plain(read(now, 8000)));
    expect(doc.blocks.filter((b, i) => b.id !== before.blocks[i].id).length).toBeLessThan(3);
    // its sign is another one now: it goes on to the end
    expect(read(t.replace('```js', '````js'), 8000, before).blocks.at(-1)!.kind).toBe('pre');
  });

  it('one very long line: a table goes on under it, and an entry is one to its end', () => {
    const picture = `![p](data:image/png;base64,${'A'.repeat(13_000)})`;
    const kinds = (t: string) => read(t, 8000).blocks.map((b) => [b.kind, !!b.plain, b.from, b.to]);
    expect(kinds(`| a | b |\n|---|---|\n| 1 | x |\n| 2 | ${picture} |\n| 3 | y |\n| 4 | z |\n\nend`).filter(([, plain]) => !plain))
      .toEqual([['table', false, 1, 3], ['table', false, 5, 6], ['p', false, 8, 8]]);
    expect(kinds(`- one\n- ${picture}\n\n    caption of it\n\n  more\n- three\n\nend`).filter(([, plain]) => !plain))
      .toEqual([['ul', false, 1, 1], ['ul', false, 7, 7], ['p', false, 9, 9]]);
  });

  it('a sign that opens code over a long paragraph, and in a second edit the one that closes it', () => {
    const log = many(1500, (i) => `${line} ${i}`);
    const doc = (open: string, close: string) => `# T\n\nintro\n\n${open}${log}\n${close}\n## After\n\nwords\n\n- a\n`;
    const plain = (d: MarkdownDocument) => d.blocks.map(({ kind, from, to, shown }) => ({ kind, from, to, shown }));
    for (const [sign, end] of [['```', '```'], ['$$', '$$'], ['<pre>', '</pre>']]) {
      const texts = [doc('', ''), doc(`${sign}\n`, ''), doc(`${sign}\n`, `${end}\n`)];
      let last: MarkdownDocument | undefined;
      for (const t of texts) { last = read(t, 8000, last); expect(plain(last)).toEqual(plain(read(t, 8000))); }
    }
  });

  it('a table that is cut has its heading and the width of its columns in each part', () => {
    const doc = read(`\n\n| name | note |\n|---|---|\n${many(900, (i) => `| ${i} | ${line} |`)}\n`, 8000);
    expect(doc.blocks.every((b) => b.kind === 'table' && b.cols!.join() === doc.blocks[0].cols!.join())).toBe(true);
    expect(doc.blocks[0].cols![1]).toBeGreaterThan(2 * doc.blocks[0].cols![0]);
    expect(doc.blocks.slice(1).every((b) => b.head === '| name | note |\n|---|---|\n')).toBe(true);
    // by its cells, not only by its letters: they are what takes the time
    const wide = read(`|${'a|'.repeat(200)}\n|${'-|'.repeat(200)}\n${`|${'a|'.repeat(200)}\n`.repeat(60)}`, 8000);
    expect(wide.blocks.every((b) => b.kind === 'table' && b.to - b.from <= 4)).toBe(true);
  });

  it('addresses by the thousand are read one by one, and every link has its own', () => {
    const doc = read(`${many(3000, (i) => `[l${i}][r${i}]\n`)}\n${many(3000, (i) => `[r${i}]: https://e.com/${i}`)}`, 8000);
    expect(doc.blocks.some((b) => b.plain)).toBe(false);
    expect(doc.blocks[2999].shown).toBe('l2999');
    expect(doc.before(doc.blocks[1500])).toContain('https://e.com/1500');
  });

  it('one endless line is shown as its text, in pieces, and what follows is read', () => {
    const endless = '[a] '.repeat(50_000);
    const doc = read(`# T\n\n${endless}\n\n## After`, 8000);
    const plain = doc.blocks.slice(1, -1);
    expect(plain.every((b) => b.plain && b.fixed && b.from === 3 && b.to === 3)).toBe(true);
    expect(plain.map((b) => b.shown).join('')).toBe(endless);
    expect(doc.blocks.at(-1)).toMatchObject({ kind: 'h2', shown: 'After', from: 5 });
  });
});

describe('what another place of the document decides', () => {
  const far = `${'filler words\n\n'.repeat(40)}`;
  const say = (d: MarkdownDocument) => d.blocks.filter((b) => b.kind).map((b) => b.shown);

  it('a link by its name has its address, however far below that stands', () => {
    const t = `See [the page][Ref  one] and [ref one].\n\n${far}[ref one]: https://e.com/x\n"A title"\n`;
    const doc = read(t, 20);
    expect(doc.blocks[0].shown).toBe('See the page and ref one.');
    expect(doc.before(doc.blocks[0])).toBe('[ref one]: https://e.com/x\n"A title"\n\n<!-- -->\n\n');
  });

  it('what only looks like an address, in a code block, gives none', () => {
    const t = `See [ref].\n\n${far}\`\`\`\n[ref]: https://e.com\n\`\`\`\n`;
    const doc = read(t, 20);
    expect(doc.blocks[0].shown).toBe('See [ref].');
    expect(doc.before(doc.blocks[0])).toBe('');
  });

  it('a call is read with the name of its footnote, not with all that says', () => {
    const doc = read(`Text[^a].\n\n${far}[^a]: ${'words '.repeat(1000)}\n`, 20);
    expect(doc.blocks[0].shown).toBe('Text1.');
    expect(doc.before(doc.blocks[0]).length).toBeLessThan(40);
    expect(doc.notesSource(doc.blocks.at(-1)!).length).toBeGreaterThan(6000);
  });

  it('footnotes are numbered as they are called and stand under the document', () => {
    const t = `One[^b] two[^a].\n\n${far}Again[^b] and three[^c].\n\n[^a]: first note\n[^b]: other *note*\n[^c]: last\n`;
    const doc = read(t, 20);
    expect(say(doc)[0]).toBe('One1 two2.');
    expect(say(doc).at(-2)).toBe('Again1 and three3.');
    expect(doc.blocks.at(-1)).toMatchObject({ kind: 'notes', shown: ['other note', 'first note', 'last'].join(CUT) });
  });
});

describe('no step takes long, whatever the text is', () => {
  const WIDE = 'words '.repeat(1700);
  it.each([
    ['a sign that opens a name, again and again in code', `# t\n\n\`\`\`\n[x]: y\n${'\\['.repeat(500).concat('\n').repeat(200)}\`\`\`\n`],
    ['a long footnote that is called often', `${'A call[^a].\n\n'.repeat(3000)}[^a]: ${WIDE}\n`],
    ['footnotes by the thousand', Array.from({ length: 3000 }, (_, i) => `Text[^${i}].\n\n[^${i}]: note ${i}\n\n`).join('')],
    ['a log that is code by its indent, with blank lines', Array.from({ length: 8000 }, (_, i) => `    line ${i} of the log with some words\n`).join('\n')],
    ['a table with many columns', `|${'a|'.repeat(200)}\n|${'-|'.repeat(200)}\n${`|${'a|'.repeat(200)}\n`.repeat(300)}`],
    ['one entry with thousands in it', `- top\n${Array.from({ length: 9000 }, (_, i) => `  - entry ${i} of it`).join('\n')}\n`],
  ])('%s', (_, t) => {
    const doc = new MarkdownDocument(t);
    let longest = 0;
    let steps = 0;
    while (!doc.done && steps < 2000) { const at = performance.now(); doc.step(); longest = Math.max(longest, performance.now() - at); steps += 1; }
    expect(steps).toBeGreaterThan(1);
    expect(doc.done).toBe(true);
    expect(longest).toBeLessThan(400); // tens of ms; whole seconds when all of it is one step
  });
});

describe('after an edit', () => {
  it('at both ends of tens of thousands of blocks that say the same, each is known again at once', () => {
    const before = read('same\n\n'.repeat(40_000), 8000);
    const doc = new MarkdownDocument(`new\n\n${before.text}new`, before);
    let longest = 0;
    while (!doc.done) { const at = performance.now(); doc.step(); longest = Math.max(longest, performance.now() - at); }
    expect(longest).toBeLessThan(600); // 0.05 s; 2 s when the list of them is moved up for each
    expect(doc.blocks.filter((b, i) => b.id === before.blocks[i - 1]?.id).length).toBeGreaterThan(39_000);
  });

  it.each(['-', '3. third', '    code line'])('what was read as part of the line above it is read again when that is gone: %s', (what) => {
    const rest = `\n\n${'words\n\n'.repeat(3000)}`;
    const before = read(`[r]: https://e.com\n${what}${rest}`, 8000);
    expect(seen(read(what + rest, 8000, before))).toEqual(seen(read(what + rest, 8000)));
  });

  it('a block that is two by itself is not taken for the second of them', () => {
    const now = '\tcode\n+ \n[ref]    [^1]: four\n- entry';
    expect(read(now, 1, read('\tcode\n+ plus\n[^2]: more\n    [^1]: four\n- entry', 1)).blocks[1].shown).toBe('+\n[ref]    [^1]: four');
  });

  it('names that came while the document was still being read are known everywhere', () => {
    const filler = 'words\n\n'.repeat(3000);
    const first = new MarkdownDocument(`See [the page][ref].\n\n${filler}end`);
    first.step(8000);
    const second = new MarkdownDocument(`${first.text}\n\n[ref]: https://e.com`, first);
    second.step(8000);
    expect(second.done).toBe(false);
    expect(read(second.text.replace('end', 'the end'), 8000, second).blocks[0].shown).toBe('See the page.');
  });

  const change = fc.record({ at: fc.nat(), cut: fc.nat({ max: 40 }), put: fc.array(fc.constantFrom(...LINES), { maxLength: 4 }).map((l) => l.join('\n')) });

  it('it has the blocks of the text it is now', () => {
    fc.assert(fc.property(text, change, fc.integer({ min: 1, max: 60 }), (t, c, size) => {
      const at = c.at % (t.length + 1);
      const now = t.slice(0, at) + c.put + t.slice(at + c.cut);
      const doc = read(now, size, read(t, size));
      const fresh = read(now, size);
      expect(seen(doc)).toEqual(asSeen(whole(now)));
      const parts = (d: MarkdownDocument) => d.blocks.map(({ shown, calls, start, end }: Block) => ({ shown, calls, start, end }));
      expect(parts(doc)).toEqual(parts(fresh));
      expect(new Set(doc.blocks.map((b) => b.id)).size).toBe(doc.blocks.length);
    }), { numRuns: 400, seed: 20261228 });
  });

  it('what a name gets elsewhere now is known in the blocks that were not read again', () => {
    const filler = 'words\n\n'.repeat(3000);
    const before = read(`See [ref].\n\n${filler}end`, 8000);
    expect(before.blocks[0].shown).toBe('See [ref].');
    const given = read(`See [ref].\n\n${filler}end\n\n[ref]: https://e.com`, 8000, before);
    expect(given.blocks[0]).toMatchObject({ shown: 'See ref.', id: before.blocks[0].id });
    expect(given.before(given.blocks[0])).toContain('https://e.com');
    expect(read(`See [ref].\n\n${filler}end`, 8000, given).blocks[0].shown).toBe('See [ref].');
  });

  it('reads the changed part only: every other block is the one it was', () => {
    const list = Array.from({ length: 4000 }, (_, i) => `- entry ${i} ${'words '.repeat(20)}`);
    const before = read(list.join('\n'), 8000);
    const now = [...list];
    now[3000] = '- changed';
    now.splice(100, 0, '- a new one');
    const doc = new MarkdownDocument(now.join('\n').replace('- a new one\n', ''), before);
    doc.step();
    expect(doc.done).toBe(true);
    expect(doc.blocks.map((b) => b.id)).toEqual(before.blocks.map((b) => b.id));
    expect(doc.blocks[3000].shown).toBe('changed');
    const longer = new MarkdownDocument(now.join('\n'), doc);
    longer.step();
    expect(longer.done).toBe(true);
    expect(longer.blocks[100].shown).toBe('a new one');
    expect(longer.blocks[3001]).toMatchObject({ id: doc.blocks[3000].id, nth: 3001, from: 3002 });
  });
});
