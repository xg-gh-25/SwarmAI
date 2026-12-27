/**
 * markdownBlocks — a block of the preview is its own source lines, by the parser's positions
 * (docs/design/2026-12-27-canvas-review-in-place.md §5). The map is read off the page the
 * real MarkdownRenderer draws, so what is checked is what a double click finds.
 */
import { describe, it, expect } from 'vitest';
import { render } from '@testing-library/react';
import MarkdownRenderer from '../../MarkdownRenderer';
import { BlockEditSurface } from '../BlockEditSurface';
import type { useBlockEdit } from '../useBlockEdit';
import { FROM, KIND, TO, blockLines, frontMatterEnd, linesOf, locate, mapSelection, plainCut, replaceLines, wordNear } from '../markdownBlocks';

const edit = { value: { box: null }, hintId: 'h' } as unknown as ReturnType<typeof useBlockEdit>;
function drawn(text: string) {
  const { container } = render(<BlockEditSurface edit={edit} markdown><MarkdownRenderer content={text} /></BlockEditSurface>);
  return [...container.querySelectorAll(`[${FROM}]`)].map((el) => ({
    kind: el.getAttribute(KIND), from: Number(el.getAttribute(FROM)), to: Number(el.getAttribute(TO)), el,
  }));
}
const map = (text: string) => drawn(text).map((b) => [b.kind, linesOf(text, b)]);

const DOC = `---
title: 复盘
tags: [a, b]
---

# 标题 Title

First paragraph,
on two lines.

- one
  - nested **bold**

    a paragraph in the item
- two

> quoted
lazy line

\`\`\`sh
# not a heading

echo hi
\`\`\`

| a | b |
|---|---|
| 1 | 2 |

<div>
raw
</div>

Setext
======

$$
x^2
$$

***

last`;
const BLOCKS = [
  ['h1', '# 标题 Title'],
  ['p', 'First paragraph,\non two lines.'],
  ['ul', '- one\n  - nested **bold**\n\n    a paragraph in the item\n- two'],
  ['blockquote', '> quoted\nlazy line'],
  ['pre', '```sh\n# not a heading\n\necho hi\n```'],
  ['table', '| a | b |\n|---|---|\n| 1 | 2 |'],
  ['html', '<div>\nraw\n</div>'],
  ['h1', 'Setext\n======'],
  ['pre', '$$\nx^2\n$$'],
  ['hr', '***'],
  ['p', 'last'],
];

describe('the source lines of each block', () => {
  it('every kind of block maps to its own lines; front matter and blank lines to none', () => {
    expect(map(DOC)).toEqual(BLOCKS);
  });

  it('the same with CRLF, and with a lone CR', () => {
    expect(map(DOC.replace(/\n/g, '\r\n'))).toEqual(BLOCKS);
    expect(map(DOC.replace(/\n/g, '\r'))).toEqual(BLOCKS);
  });

  it('the parsed document gives the lines the page does', () => {
    expect(blockLines(DOC)).toEqual(drawn(DOC).map(({ from, to }) => ({ from, to })));
  });

  it('a fence that is never closed ends with the text, not after it', () => {
    expect(map('a\n\n```\nb\n')).toEqual([['p', 'a'], ['pre', '```\nb']]);
  });

  it('the list of footnotes is no block: it has no lines of its own', () => {
    expect(map('Text[^1]\n\n[^1]: note').map(([k]) => k)).toEqual(['p']);
  });

  it('front matter: closed, on the first line, with metadata right under it', () => {
    expect(frontMatterEnd('---\na: 1\n---\nx')).toBe(3);
    expect(frontMatterEnd('\uFEFF---\r\na: 1\r\n---\r\nx')).toBe(3);
    expect(frontMatterEnd('---\na: 1\n')).toBe(0);
    expect(frontMatterEnd('---\n\n# T\n\n---\n')).toBe(0); // two rules
    expect(frontMatterEnd('\n---\na: 1\n---\n')).toBe(0);
    expect(frontMatterEnd('---\n# Doc\n\ntext\n\n---\n\nmore')).toBe(0); // a document that starts with a rule
    expect(frontMatterEnd('---\n# a comment\n"a b": 1\n- x\n---\n')).toBe(5);
  });

  it('without the surface the page is the renderer\'s own, block for block', () => {
    const plain = render(<MarkdownRenderer content={DOC} />).container;
    expect(plain.querySelector('.md-block')).toBeNull();
    const marked = render(<BlockEditSurface edit={edit} markdown><MarkdownRenderer content={DOC} /></BlockEditSurface>).container;
    marked.querySelectorAll('.md-block').forEach((el) => el.replaceWith(...el.childNodes));
    expect(marked.querySelector('.markdown-content')!.innerHTML).toBe(plain.querySelector('.markdown-content')!.innerHTML);
  });
});

describe('an edit', () => {
  it('changes only the block\'s lines, whatever the line ends', () => {
    for (const eol of ['\n', '\r\n']) {
      const text = `${DOC}\n\n`.replace(/\n/g, eol);
      for (const b of blockLines(text)) {
        const out = replaceLines(text, b, 'X\nY');
        const lines = text.split(eol);
        expect(out).toBe([...lines.slice(0, b.from - 1), 'X', 'Y', ...lines.slice(b.to)].join(eol));
      }
    }
  });
});

describe('locate — the block in a document that changed', () => {
  const base = '# T\n\none\n\nsame\n\ntwo\n\nsame\n\nend';
  const two = { from: 7, to: 7 };
  it('follows it down and up', () => {
    expect(locate(base, two, `new\n\n${base}`)).toEqual({ from: 9, to: 9 });
    expect(locate(base, two, base.replace('one\n\n', ''))).toEqual({ from: 5, to: 5 });
  });
  it('stays when only what is after it changed', () => {
    expect(locate(base, two, `${base}\n\nmore`)).toEqual(two);
  });
  it('is found between two changes', () => {
    expect(locate(base, two, base.replace('# T', '# T\n\nintro').replace('end', 'END'))).toEqual({ from: 9, to: 9 });
  });
  it('is null when the block itself changed, or is gone', () => {
    expect(locate(base, two, base.replace('two', 'TWO'))).toBeNull();
    expect(locate(base, two, base.replace('two\n\n', ''))).toBeNull();
  });
  it('is null when a line was added to it, on either side', () => {
    expect(locate(base, two, base.replace('two', 'two\nand more'))).toBeNull();
    expect(locate(base, two, base.replace('two', 'before\ntwo'))).toBeNull();
    expect(locate(base, two, base.replace('two', 'two\n---'))).toBeNull(); // a heading now
  });
  it('is null when it was put inside something else', () => {
    expect(locate(base, two, base.replace('one', '```\none'))).toBeNull();
  });
  it('never picks one of two alike', () => {
    const first = { from: 5, to: 5 };
    expect(locate(base, first, '# U\n\nsame\n\nEND')).toBeNull();
    expect(locate(base, first, base.replace('# T', '# U').replace('end', 'END'))).toBeNull();
    // one of two like blocks was removed: both ends of the document match the one that is left
    const a = '# A\n\nTODO\n\n# B\n\nTODO\n';
    expect(locate(a, { from: 7, to: 7 }, '# A\n\nTODO\n')).toBeNull();
    const abc = 'A\n\n- x\n\nB\n\n- x\n\nC\n\n- x';
    expect(locate(abc, { from: 7, to: 7 }, 'A\n\n- x\n\nC\n\n- x')).toBeNull();
    expect(locate(abc, { from: 3, to: 3 }, 'A\n\n- x\n\nC\n\n- x')).toBeNull(); // which one is left is not known
    // a like block was added next to it
    expect(locate('A\n\nTODO', { from: 3, to: 3 }, 'A\n\nTODO\n\nTODO')).toBeNull();
  });
  it('follows a block of its own past blank lines that match from both ends', () => {
    expect(locate('one\n\ntwo', { from: 3, to: 3 }, 'one\n\nnew\n\ntwo')).toEqual({ from: 5, to: 5 });
    expect(locate('one\n\nnew\n\ntwo', { from: 5, to: 5 }, 'one\n\ntwo')).toEqual({ from: 3, to: 3 });
  });
});

describe('a selection on the source', () => {
  const cut = (source: string, selected: string, nth = 0) => {
    const [b] = drawn(source);
    const text = b.el.textContent!;
    let at = -1;
    for (let i = 0; i <= nth; i++) at = text.indexOf(selected, at + 1);
    expect(at).toBeGreaterThanOrEqual(0);
    const span = plainCut(source, text, text.slice(0, at), selected);
    return span && source.slice(0, span[0]) + source.slice(span[1]);
  };
  it('plain text is cut where it was selected, not where the word comes first', () => {
    expect(cut('one two one two', 'two', 1)).toBe('one two one ');
    expect(cut('保留【待填】这句', '【待填】')).toBe('保留这句');
    expect(cut('one two three', 'two ')).toBe('one three');
    expect(cut('- a\n- b c\n  - d e', ' e')).toBe('- a\n- b c\n  - d');
    expect(cut('- a\n  second line here', ' line')).toBe('- a\n  second here');
    expect(cut('| a | b c |\n|--|--|\n| 1 | 2 |', ' c')).toBe('| a | b |\n|--|--|\n| 1 | 2 |');
    expect(cut('**bold text** end', 'text')).toBeNull(); // `**bold **` is not bold
    expect(cut('**bold text** end', ' text')).toBe('**bold** end');
  });
  it('not over a line end the source indents: what is taken away would not be what was selected', () => {
    expect(cut('- one two\n  three four', 'two\nthree')).toBeNull();
    expect(cut('one two\nthree four', 'two\nthree ')).toBe('one four');
  });
  it('not across markup, not what the source writes in another way', () => {
    expect(cut('a **b** c', 'a b')).toBeNull();
    expect(cut('a **b** c', 'b')).toBeNull();          // leaves ****
    expect(cut('see [here](u) now', 'here')).toBeNull(); // leaves a link with no text
    expect(cut('a &amp; b', '&')).toBeNull();
    expect(cut('a \\* b', '*')).toBeNull();
    expect(cut('run `x y` now', 'x')).toBeNull();
    expect(cut('```\ncode here\n```', 'here')).toBeNull();
    expect(cut('<div>\nraw text\n</div>', 'raw')).toBeNull();
  });
  it('not when what is left would mean something else', () => {
    expect(cut('see # one', 'see ')).toBeNull();
    expect(cut('in 1. go', 'in ')).toBeNull();
    expect(cut('x > y', 'x ')).toBeNull();
  });
  it('the caret goes to the word: by the map, else by the same count of that word', () => {
    expect(mapSelection('a **b** a', 'a b a', 'a b ', 'a')).toEqual([8, 9]);
    expect(wordNear('`go` then `go`', 'go then ', 'go')).toEqual([11, 13]);
    expect(wordNear('abc', '', 'zzz')).toEqual([3, 3]);
  });
});
