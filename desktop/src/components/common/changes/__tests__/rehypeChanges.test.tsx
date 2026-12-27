/**
 * rehypeChanges — how a change is drawn into the preview's own tree.
 *
 * Methodology: the preview's Markdown pipeline (its remark plugins, the source blocks, then
 * this step) rendered to HTML; what is struck through and what is marked new is read from it.
 *
 * Questions: are all changed words of a block marked, inside code and links too; does what is
 * drawn without the struck words read as the new text; is a removed block where it was; is a
 * change with no words of its own (an address, a footnote) shown as its source?
 */
import { it, expect } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import ReactMarkdown from 'react-markdown';
import { remarkPlugins } from '../../MarkdownRenderer';
import { blockLines, rehypeSourceBlocks } from '../../blockEdit/markdownBlocks';
import { changesOf } from '../textChanges';
import { rehypeChanges } from '../rehypeChanges';

function draw(before: string, now: string) {
  const plugins = [rehypeSourceBlocks, [rehypeChanges, changesOf(before, now, blockLines(now))]];
  const html = renderToStaticMarkup(<ReactMarkdown remarkPlugins={remarkPlugins} rehypePlugins={plugins as never}>{now}</ReactMarkdown>);
  const page = new DOMParser().parseFromString(html, 'text/html').body;
  const words = (tag: string) => [...page.querySelectorAll(tag)].map((e) => e.textContent!.trim());
  return { page, gone: words('md-gone'), fresh: words('md-new'), changes: page.querySelectorAll('md-change').length };
}

it('marks each changed word of a paragraph, not only the first', () => {
  const { gone, fresh } = draw('The red fox and the slow dog ran home.\n', 'The brown fox and the quick dog ran home.\n');
  expect(gone).toEqual(['red', 'slow']);
  expect(fresh).toEqual(['brown', 'quick']);
});

it('marks them in bold, which stays bold, and inline code as one piece (it is coloured as one)', () => {
  const { page, gone, fresh } = draw('Run `make all` and **wait long** then.\n', 'Run `make one` and **wait short** then.\n');
  expect([gone, fresh]).toEqual([['all', 'long'], ['make one', 'short']]);
  expect(page.querySelector('md-new > code')!.textContent).toBe('make one');
  expect(page.querySelector('strong md-new')!.textContent).toBe('short');
});

it('a removed block stands between the blocks it stood between', () => {
  const { page, changes } = draw('One.\n\nGone.\n\nTwo.\n\nThree.\n', 'One.\n\nTwo!\n\nThree.\n');
  const text = page.textContent!.replace(/\s+/g, ' ');
  expect(changes).toBeGreaterThan(0);
  expect(text.indexOf('One.')).toBeLessThan(text.indexOf('Gone.'));
  expect(text.indexOf('Gone.')).toBeLessThan(text.indexOf('Three.'));
});

it('a line of code in a list is marked there', () => {
  const list = (code: string) => `- step\n\n  \`\`\`sh\n  ${code}\n  \`\`\`\n- next\n`;
  const { gone, fresh, changes } = draw(list('run old'), list('run new'));
  expect(changes).toBe(1);
  expect(gone.join(' ')).toContain('old');
  expect(fresh.join(' ')).toContain('new');
});

it.each([
  ['a link\'s address', 'See [the page](http://old.example) now.\n', 'See [the page](http://new.example) now.\n', 'old.example'],
  ['a footnote', 'Text.[^1]\n\n[^1]: Old note.\n', 'Text.[^1]\n\n[^1]: New note.\n', 'Old'],
])('%s: the old one can be read', (_n, before, now, old) => {
  const { gone, changes } = draw(before, now);
  expect(changes).toBe(1);
  expect(gone.join(' ')).toContain(old);
});
