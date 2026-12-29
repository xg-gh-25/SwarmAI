/**
 * The preview of a long Markdown file: what works in a short one works in it, though most of it
 * is not on the page (docs/design/2026-12-27-canvas-review-in-place.md §9).
 *
 * Methodology: the REAL FileViewer, FileEditorCore and MarkdownRenderer over a small disk that
 * checks revisions like the backend. The page has no layout in jsdom, so a view is taken as
 * 900 px high; that nothing moves while one reads is windowed.test.ts, and what the engines do
 * with it scripts/canvas-large-files and the Feature Map walk.
 *
 * Questions: is every block of the file reachable, and drawn as in a short file? Do find and
 * the outline reach text that is not on the page? Does an edit write exactly the block's own
 * lines, and a comment name them, far down? Is a rewritten file shown at the same place, and
 * what a turn changed framed?
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { createRef, useRef } from 'react';
import FileViewer from '../../../file-viewer/FileViewer';
import MarkdownRenderer from '../../MarkdownRenderer';
import { ThemeProvider } from '../../../../contexts/ThemeContext';
import { INJECT_CHAT_INPUT, type InjectChatInputDetail } from '../../../../pages/chat/injectChatInput';
import { changesOf } from '../../changes/textChanges';
import type { ChangesView } from '../../changes/ChangeParts';
import { blocksOf, isLong } from '../blocksOf';
import { LongMarkdown, useMarkdownDocument, type LongView } from '../LongMarkdown';

let disk = '';
const puts: string[] = [];
const rev = (s: string) => `${s.length}:${s.slice(0, 40)}:${s.slice(-40)}`;
vi.mock('../../../../services/api', () => ({
  default: {
    get: vi.fn(async (url: string) => (url === '/workspace/file'
      ? { data: { content: disk, revision: rev(disk), encoding: 'utf-8', size: disk.length, readonly: false } }
      : { data: url === '/workspace/file/committed' ? { content: '' } : {} })),
    put: vi.fn(async (_url: string, body: { content: string; expected_revision?: string }) => {
      if (body.expected_revision !== rev(disk)) throw Object.assign(new Error('changed_on_disk'), { statusCode: 409, detail: 'changed_on_disk' });
      disk = body.content;
      puts.push(body.content);
      return { data: { revision: rev(disk) } };
    }),
  },
}));

const entry = (i: number) => `- **Entry ${i}:** words of [the note][ref] and \`file_${i}.ts\`,\n  and a second line.`;
/** Headings every 50 entries, a paragraph and code under each; the address at the very end. */
const DOC = ['---', 'title: x', '---', '', '# Long', ''].concat(
  Array.from({ length: 1000 }, (_, i) => (i % 50 ? entry(i) : `\n## Part ${i / 50}\n\nIntro of part ${i / 50}, once zanzibar${i / 50}x.\n\n\`\`\`sh\nmake part-${i / 50}\n\`\`\`\n\n${entry(i)}`)),
  ['', '[ref]: https://example.com/note "The note"', '']).join('\n');
const lineOf = (text: string) => DOC.slice(0, DOC.indexOf(text)).split('\n').length;

const marks = new Map<string, Set<AbstractRange>>();
let injected: InjectChatInputDetail[] = [];
const onInject = (e: Event) => { const d = (e as CustomEvent<InjectChatInputDetail>).detail; injected.push({ ...d }); d.outcome = 'sent'; };
beforeEach(() => {
  disk = DOC; puts.length = 0; injected = []; marks.clear();
  vi.stubGlobal('CSS', { ...globalThis.CSS, highlights: marks });
  vi.stubGlobal('Highlight', class extends Set<AbstractRange> { priority = 0; constructor(...r: AbstractRange[]) { super(r); } });
  window.addEventListener(INJECT_CHAT_INPUT, onInject);
});
afterEach(() => { window.removeEventListener(INJECT_CHAT_INPUT, onInject); window.getSelection()?.removeAllRanges(); vi.unstubAllGlobals(); });

const file = { filePath: '/ws/a.md', fileName: 'a.md' };
async function open(text = DOC) {
  disk = text;
  const view = render(<ThemeProvider><FileViewer initialFile={file} onClose={vi.fn()} onDirtyChange={vi.fn()} /></ThemeProvider>);
  await waitFor(() => expect(screen.getByTestId('long-markdown').dataset.read).toBe('all'));
  await act(async () => {});
  return view;
}
const preview = () => screen.getByTestId('markdown-preview-box');
const block = (text: string) => [...preview().querySelectorAll<HTMLElement>('.md-block')].find((b) => b.textContent!.includes(text));
const field = () => screen.getByTestId('search-input') as HTMLInputElement;
const count = () => screen.getByTestId('search-bar').querySelector('[role="status"]')!.textContent;
async function find(query: string, says: string) {
  if (!screen.queryByTestId('search-bar')) fireEvent.keyDown(document.activeElement ?? document, { key: 'f', metaKey: true });
  fireEvent.change(field(), { target: { value: query } });
  await waitFor(() => expect(count()).toBe(says));
}
const current = () => [...(marks.get('swarm-find-current') ?? [])].map((r) => r.startContainer.nodeValue!.slice(r.startOffset, r.endOffset));
/** Select *text* in *el* as the pointer would. */
function select(text: string, el: HTMLElement) {
  const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) {
    const at = (n.nodeValue ?? '').indexOf(text);
    if (at < 0) continue;
    const r = document.createRange();
    r.setStart(n, at); r.setEnd(n, at + text.length);
    r.getBoundingClientRect = () => ({ top: 100, bottom: 120, left: 40, right: 200, width: 160, height: 20, x: 40, y: 100, toJSON: () => ({}) });
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(r);
    fireEvent.mouseUp(n.parentElement!);
    return n.parentElement!;
  }
  throw new Error(`not shown: ${text}`);
}
async function rewrite(text: string) {
  disk = text;
  await act(async () => {
    window.dispatchEvent(new CustomEvent('swarm:file-changed', { detail: { path: '/ws/a.md' } }));
    await new Promise((r) => setTimeout(r, 300));
  });
}

/** The document by itself, with its view. */
function Alone({ text, handle, changes = null }: { text: string; handle: React.Ref<LongView>; changes?: ChangesView | null }) {
  const { doc, read } = useMarkdownDocument(text);
  const box = useRef<HTMLDivElement>(null);
  return <div ref={box} data-testid="box">{doc && <LongMarkdown doc={doc} read={read} viewRef={box} basePath="/ws" changes={changes} handle={handle} />}</div>;
}
async function alone(text: string, changes: ChangesView | null = null) {
  const handle = createRef<LongView>();
  render(<Alone text={text} handle={handle} changes={changes} />);
  await waitFor(() => expect(screen.getByTestId('long-markdown').dataset.read).toBe('all'));
  return handle.current!;
}

describe('what is on the page', () => {
  it('a small part of the file is; every block of it can be brought there', async () => {
    const view = await alone(DOC);
    expect(view.blocks.length).toBeGreaterThan(1040);
    const seen = new Set<number>();
    for (const b of view.blocks) {
      let el: HTMLElement | null = null;
      act(() => { el = view.goToBlock(b, 0); });
      expect(el, b.shown).toBeTruthy();
      expect(el!.textContent!.replace(/\s+/g, ' ')).toContain(b.shown.replace(/\s+/g, ' ').trim().slice(0, 30));
      expect(screen.getByTestId('long-markdown').children.length).toBeLessThan(150);
      seen.add(b.from);
    }
    expect(seen.size).toBe(view.blocks.length);
  });

  it('each is drawn as in a short document', async () => {
    const KINDS = [
      '# One', 'A paragraph with **bold**, `code`, a [link](https://a.b "t"), a [name][ref] and $x^2$.', '> quoted\n> twice',
      '- a\n- b\n  - deeper\n    1. and deeper\n- [x] done\n- [ ] open', '3. three\n4. four', '- loose\n\n- list\n\n  second paragraph',
      '| a | b |\n| --- | :-: |\n| 1 | 2 |', '```js\nconst a = 1;\n```', '***', 'Line one\\\nline two', '<div>html</div>', 'A note[^1] and one more[^two].', '## Last',
    ];
    const text = `${KINDS.join('\n\n')}\n\n[ref]: https://example.com/note "The note"\n\n[^1]: First note.\n\n[^two]: Second *note*.\n`;
    const view = await alone(text.replace('# One', `# One\n\n${'filler words\n\n'.repeat(3000)}`));
    const whole = document.createElement('div');
    render(<MarkdownRenderer content={text} className="canvas-doc" basePath="/ws" />, { container: document.body.appendChild(whole) });
    /** The elements with their text, without what only says where they stand. */
    const read = (el: Element) => {
      const copy = el.cloneNode(true) as Element;
      copy.querySelectorAll('.md-block').forEach((b) => b.replaceWith(...b.childNodes));
      copy.querySelectorAll('*').forEach((e) => { for (const a of [...e.attributes]) if (!['href', 'title', 'start', 'checked', 'type'].includes(a.name)) e.removeAttribute(a.name); });
      return copy.innerHTML.replace(/\s+/g, ' ').replace(/> </g, '><').trim();
    };
    const pieces: string[] = [];
    for (const b of view.blocks) {
      if (b.shown.trim() === 'filler words') continue;
      act(() => { view.goToBlock(b, 0); });
      pieces.push(read(view.elementOf(b)!.querySelector('.markdown-content')!));
    }
    // the entries of a list are lists of one: put together they are the list
    const drawn = pieces.join('').replace(/<\/ul><ul[^>]*>/g, '').replace(/<\/ol><ol[^>]*>/g, '').replace(/ start="\d+"/g, '');
    const short = read(whole.querySelector('.markdown-content')!).replace(/ start="\d+"/g, '');
    expect(drawn.replace(/\s/g, '')).toBe(short.replace(/\s/g, ''));
  });

  it('a link by its name works though its address stands at the end of the file', async () => {
    await open();
    const link = block('Entry 1:')!.querySelector('a')!;
    expect(link.title).toBe('https://example.com/note');
  });
});

describe('find', () => {
  it('counts the whole file, and goes to what is not on the page', async () => {
    await open();
    await find('words of', '1 of 1000');
    expect(block('Entry 777:')).toBeUndefined();
    await find('entry 777:', '1 of 1');
    expect(block('Entry 777:')).toBeTruthy();
    expect(current()).toEqual(['Entry 777:']);
    fireEvent.change(field(), { target: { value: 'WORDS of' } }); // from what is in view on
    await waitFor(() => expect(count()).toMatch(/^77\d of 1000$/));
    const at = parseInt(count()!, 10);
    for (let i = 0; i < 30; i++) fireEvent.keyDown(field(), { key: 'Enter' });
    expect(count()).toBe(`${at + 30} of 1000`);
    expect(block(`Entry ${at + 29}:`)!.contains([...marks.get('swarm-find-current')!][0].startContainer)).toBe(true);
    fireEvent.keyDown(field(), { key: 'Enter', shiftKey: true });
    expect(count()).toBe(`${at + 29} of 1000`);
  });

  it('finds what a person reads, not how it is written', async () => {
    await open();
    await find('the note and file_321.ts', '1 of 1');
    expect(block('Entry 321:')).toBeTruthy();
    await find('](https', '0 of 0');
    await find('title: x', '1 of 1');
  });
});

describe('while the document is still being read', () => {
  const LATER = `${DOC}${Array.from({ length: 2000 }, (_, i) => entry(i + 1000)).join('\n')}\n\n## The very end\n\nneedle\n`;

  it('find says so, and goes to the first one when it comes', async () => {
    disk = LATER;
    render(<ThemeProvider><FileViewer initialFile={file} onClose={vi.fn()} onDirtyChange={vi.fn()} /></ThemeProvider>);
    await screen.findByTestId('long-markdown');
    fireEvent.keyDown(document, { key: 'f', metaKey: true });
    fireEvent.change(field(), { target: { value: 'needle' } });
    expect(screen.getByTestId('long-markdown').dataset.read).toBe('part');
    expect(count()).toBe('Still reading: 0 of 0 so far');
    await waitFor(() => expect(count()).toBe('1 of 1'));
    await waitFor(() => expect(block('needle')).toBeTruthy());
    expect(current()).toEqual(['needle']);
  });

  it('and so does the outline', async () => {
    disk = LATER.replace('needle', 'another one'); // not one that was read lately
    render(<ThemeProvider><FileViewer initialFile={file} onClose={vi.fn()} onDirtyChange={vi.fn()} /></ThemeProvider>);
    fireEvent.click(await screen.findByTestId('preview-outline-button'));
    expect(screen.getByTestId('outline-reading')).toHaveTextContent('Reading the rest');
    await waitFor(() => expect(screen.queryByTestId('outline-reading')).toBeNull());
    expect(await screen.findByRole('option', { name: /The very end/ })).toBeTruthy();
  });
});

describe('the outline', () => {
  it('of thousands of headings has them all, those that are looked at on the page', async () => {
    await open(Array.from({ length: 3000 }, (_, i) => `## Heading ${i + 1}\n\nwords\n`).join('\n'));
    fireEvent.click(await screen.findByTestId('preview-outline-button'));
    const list = screen.getByTestId('preview-outline');
    expect(screen.getAllByRole('option').length).toBeLessThan(200);
    fireEvent.keyDown(list, { key: 'End' });
    const last = screen.getByRole('option', { name: /Heading 3000/ });
    expect(last).toHaveAttribute('aria-selected', 'true');
    expect(last).toHaveAttribute('aria-setsize', '3000');
    fireEvent.keyDown(list, { key: 'Enter' });
    await waitFor(() => expect(block('Heading 3000')).toBeTruthy());
  });

  it('has every heading, and goes to one near the end', async () => {
    await open();
    fireEvent.click(await screen.findByTestId('preview-outline-button'));
    const rows = screen.getAllByTestId('preview-outline-row');
    expect(rows.map((r) => r.textContent!.replace(/You are here|Here/i, ''))).toHaveLength(21);
    expect(block('Part 19')).toBeUndefined();
    fireEvent.click(rows[20]);
    await waitFor(() => expect(block('Part 19')).toBeTruthy());
    expect(block('Intro of part 19')).toBeTruthy();
  });
});

describe('far down the file', () => {
  it('an edit writes its own lines and no other, and can be undone', async () => {
    await open();
    await find('entry 888:', '1 of 1');
    fireEvent.keyDown(field(), { key: 'Escape' });
    fireEvent.doubleClick(select('words', block('Entry 888:')!));
    const box = screen.getByTestId('block-edit-input') as HTMLTextAreaElement;
    expect(box.value).toBe(entry(888));
    fireEvent.change(box, { target: { value: entry(888).replace('words', 'WORDS') } });
    act(() => box.blur());
    await waitFor(() => expect(puts).toHaveLength(1));
    const [was, now] = [DOC.split('\n'), disk.split('\n')];
    expect(now.flatMap((l, i) => (l === was[i] ? [] : [i + 1]))).toEqual([lineOf('- **Entry 888:')]);
    expect(now).toHaveLength(was.length);
    await waitFor(() => expect(block('Entry 888:')!.textContent).toContain('WORDS'));
    fireEvent.click(await screen.findByTestId('block-edit-undo'));
    await waitFor(() => expect(disk).toBe(DOC));
  });

  it('a box left for Edit, after the file was written elsewhere, saves its entry and asks nothing', async () => {
    await open();
    await find('entry 888:', '1 of 1');
    fireEvent.keyDown(field(), { key: 'Escape' });
    fireEvent.doubleClick(select('words', block('Entry 888:')!));
    fireEvent.change(screen.getByTestId('block-edit-input'), { target: { value: entry(888).replace('words', 'WORDS') } });
    const now = DOC.replace('**Entry 5:** words', '**Entry 5:** changed words');
    await rewrite(now);
    fireEvent.click(screen.getByTestId('editor-view-source'));
    await waitFor(() => expect(disk).toBe(now.replace(entry(888), entry(888).replace('words', 'WORDS'))));
  });

  it('a comment names the lines of its block', async () => {
    await open();
    await find('entry 888:', '1 of 1');
    select('words', block('Entry 888:')!);
    fireEvent.click(await screen.findByTestId('selection-attach-btn'));
    const line = lineOf('- **Entry 888:');
    expect(injected[0].text).toContain(`From \`/ws/a.md\` lines ${line}-${line + 1}:`);
    expect(injected[0].text).toContain('> words');
  });
});

describe('by the keyboard', () => {
  it('Tab reaches the first paragraph though what stands over it is not edited here', async () => {
    await open();
    const stops = [...preview().querySelectorAll<HTMLElement>('.md-block')].filter((b) => b.tabIndex === 0);
    expect(stops.map((b) => b.textContent)).toEqual(['Long']);
  });

  it('↓ goes past a line that is only shown', async () => {
    await open(`# Top\n\nbefore\n\n${'x'.repeat(40_000)}\n\nafter\n`);
    act(() => block('before')!.focus());
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowDown' });
    expect(document.activeElement!.textContent).toBe('after');
  });
});

describe('a block that is cut', () => {
  it('a table: find counts what is seen, not a heading that is not there again', async () => {
    const rows = Array.from({ length: 700 }, (_, i) => `| row ${i} | open and some more words |`).join('\n');
    const view = await alone(`# T\n\n| name | Status |\n|---|---|\n${rows}\n`);
    const parts = view.blocks.filter((b) => b.kind === 'table');
    expect(parts.length).toBeGreaterThan(3);
    const heads: number[] = [];
    const cols: string[] = [];
    for (const p of parts) {
      act(() => { view.goToBlock(p, 0); });
      const el = view.elementOf(p)!;
      heads.push(el.querySelectorAll('thead').length);
      cols.push([...el.querySelectorAll('col')].map((c) => c.getAttribute('style')).join());
    }
    expect(heads).toEqual(parts.map((_, i) => (i ? 0 : 1)));
    expect(new Set(cols).size).toBe(1);
    expect(cols[0]).toMatch(/^width: ?\d+em;?,width/);
  });

  it('footnotes: numbered on from one part to the next', async () => {
    const view = await alone(`# T\n\n${Array.from({ length: 400 }, (_, i) => `Text ${i}[^n${i}].\n\n[^n${i}]: what note ${i} says, in some words\n`).join('\n')}`);
    const notes = view.blocks.filter((b) => b.kind === 'notes');
    expect(notes.length).toBeGreaterThan(3);
    act(() => { view.goToBlock(notes[2], 0); });
    const list = [...document.querySelectorAll('section[data-footnotes] ol')].find((l) => l.textContent!.includes(`what note ${notes[2].nth} says`)) as HTMLOListElement;
    expect(list.start).toBe(notes[2].nth! + 1);
  });
});

describe('the file is written anew', () => {
  it('what is read stays in view, also when lines came over it', async () => {
    await open();
    await find('entry 500:', '1 of 1');
    fireEvent.keyDown(field(), { key: 'Escape' });
    const el = block('Entry 500:')!;
    await rewrite(DOC.replace('# Long\n', `# Long\n\n${'New words.\n\n'.repeat(200)}`));
    expect(block('Entry 500:')).toBe(el); // not even drawn again
    expect(el.getAttribute('data-md-from')).toBe(String(lineOf('- **Entry 500:') + 401));
    await rewrite('# Short now\n');
    expect(screen.queryByTestId('long-markdown')).toBeNull();
    expect(preview().textContent).toContain('Short now');
  });
});

describe('select all and copy', () => {
  /** What a browser tells when "Select All" is chosen with no text field in the focus. */
  const selectAll = (target: Element = document.body) => {
    const e = new Event('selectstart', { bubbles: true, cancelable: true });
    act(() => { target.dispatchEvent(e); });
    return e.defaultPrevented;
  };
  const copied = async () => {
    const clip: Record<string, string> = {};
    const e = Object.assign(new Event('copy', { bubbles: true, cancelable: true }), { clipboardData: { setData: (type: string, v: string) => { clip[type] = v; } } });
    await act(async () => { document.body.dispatchEvent(e); });
    return { mine: e.defaultPrevented, text: clip['text/plain'], html: clip['text/html'] };
  };

  it('takes the whole document and nothing round it, and stays while one scrolls', async () => {
    await open();
    act(() => block('Long')!.focus());
    expect(selectAll()).toBe(true);
    fireEvent.keyUp(preview(), { key: 'a' });
    expect(screen.queryByTestId('selection-attach-btn')).toBeNull(); // it is to be copied, not commented on
    for (const place of ['1 of 1', '']) {
      const range = window.getSelection()!.getRangeAt(0);
      expect([range.startContainer, range.endContainer]).toEqual([preview(), preview()]);
      expect(range.toString()).not.toMatch(/Preview|a\.md/);
      const { text, html } = await copied();
      expect(text.startsWith('title: x\nLong\nPart 0\nIntro of part 0, once zanzibar0x.\n\nmake part-0\nEntry 0: words of the note and file_0.ts,\nand a second line.\nEntry 1:')).toBe(true);
      expect(text.endsWith('\nEntry 999: words of the note and file_999.ts,\nand a second line.')).toBe(true);
      expect(text.match(/^Entry \d+:/gm)).toHaveLength(1000);
      const page = new DOMParser().parseFromString(html, 'text/html').body;
      expect(page.querySelectorAll('li')).toHaveLength(1000);
      expect(page.querySelectorAll('ul')).toHaveLength(20);
      expect(page.querySelectorAll('li a[href="https://example.com/note"]')).toHaveLength(1000);
      if (!place) break;
      // another part of it is on the page now
      act(() => { preview().scrollTop = 9000; fireEvent.scroll(preview()); });
      expect(block('Entry 0:')).toBeUndefined();
    }
  });

  it('elsewhere is what it was: in a text field, and with the focus in another part of the app', async () => {
    await open();
    const chat = document.body.appendChild(document.createElement('textarea'));
    act(() => block('Long')!.focus());
    expect(selectAll(chat)).toBe(false);
    const sel = window.getSelection()!;
    const caret = () => sel.collapse(block('Long')!.querySelector('h1')!.firstChild!, 2);
    act(() => chat.focus());
    caret(); // one that was left in the text
    expect(selectAll()).toBe(false);
    act(() => chat.blur());
    caret();
    expect(selectAll()).toBe(true); // nothing has the focus: it is where the caret is
    sel.removeAllRanges();
    expect(selectAll()).toBe(false);
    // with the words of the chat selected too, all of that is copied, as text
    const r = document.createRange();
    r.selectNodeContents(document.body);
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(r);
    const { text, html } = await copied();
    expect(html).toBeUndefined();
    expect(text).toContain('Entry 999:');
    expect(text).toContain('Preview');
    chat.remove();
  });

  it('a selection over what is not on the page has it all, from the first letter to the last', async () => {
    await open();
    const at = (text: string, el: HTMLElement): [Node, number] => {
      const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
      for (let n = walk.nextNode(); n; n = walk.nextNode()) { const i = n.nodeValue!.indexOf(text); if (i >= 0) return [n, i]; }
      throw new Error(text);
    };
    const from = at('second line', block('Entry 3:')!);
    window.getSelection()!.collapse(...from); // pressed there: it stays on the page
    act(() => { preview().scrollTop = 20_000; fireEvent.scroll(preview()); });
    const last = [...preview().querySelectorAll<HTMLElement>('.md-block')].filter((b) => /^Entry/.test(b.textContent!.trim())).at(-1)!;
    const n = Number(/\d+/.exec(last.textContent!)![0]);
    expect(n).toBeGreaterThan(200);
    expect(block('Entry 100:')).toBeUndefined();
    const to = at('words of', last);
    window.getSelection()!.setBaseAndExtent(...from, to[0], to[1] + 6);
    const { text, html } = await copied();
    expect(text.startsWith('second line.\nEntry 4: words of')).toBe(true);
    expect(text.endsWith(`\nEntry ${n}: words`)).toBe(true);
    expect(text.match(/^Entry \d+:/gm)).toHaveLength(n - 3);
    const page = new DOMParser().parseFromString(html, 'text/html').body;
    expect([...page.querySelectorAll('li strong')].map((s) => s.textContent)).toEqual(Array.from({ length: n - 3 }, (_, i) => `Entry ${i + 4}:`));
    expect(page.querySelector('[class], [data-row], button')).toBeNull();
  });

  it('a selection that is all on the page is the browser\'s own to copy', async () => {
    await open();
    select('words', block('Entry 3:')!);
    expect((await copied()).mine).toBe(false);
  });

  it('while the document is still being read, waits for the rest of it', async () => {
    const text = `${DOC}${Array.from({ length: 4000 }, (_, i) => entry(i + 1000)).join('\n')}\n\nThe very last words.\n`;
    disk = text;
    const write = vi.fn(async (items: { of: Record<string, Promise<Blob>> }[]) => { await Promise.all(Object.values(items[0].of)); });
    vi.stubGlobal('ClipboardItem', class { of: unknown; constructor(of: unknown) { this.of = of; } });
    vi.stubGlobal('navigator', { ...navigator, clipboard: { write } });
    render(<ThemeProvider><FileViewer initialFile={file} onClose={vi.fn()} onDirtyChange={vi.fn()} /></ThemeProvider>);
    await screen.findByTestId('long-markdown');
    act(() => block('Long')!.focus());
    selectAll();
    expect(screen.getByTestId('long-markdown').dataset.read).toBe('part');
    const { mine, text: now } = await copied();
    expect([mine, now]).toEqual([true, undefined]); // nothing that is only a part of it
    await waitFor(() => expect(write).toHaveBeenCalled());
    const made = await write.mock.calls[0][0][0].of['text/plain'];
    const said = await new Promise<string>((r) => { const f = new FileReader(); f.onload = () => r(String(f.result)); f.readAsText(made); });
    expect(said.endsWith('and a second line.\nThe very last words.')).toBe(true);
    expect(said.match(/^Entry \d+:/gm)).toHaveLength(5000);
  });

  it('a short document: all of it too, and nothing round it', async () => {
    disk = '# Short\n\nwords\n';
    render(<ThemeProvider><FileViewer initialFile={file} onClose={vi.fn()} onDirtyChange={vi.fn()} /></ThemeProvider>);
    await waitFor(() => expect(preview().textContent).toContain('words'));
    act(() => screen.getByTestId('file-editor-core').focus()); // where a click beside the text puts it
    expect(selectAll()).toBe(true);
    expect(window.getSelection()!.getRangeAt(0).startContainer).toBe(preview());
    expect((await copied()).mine).toBe(false);
    fireEvent.click(screen.getByTestId('editor-view-source'));
    expect(selectAll()).toBe(false); // Edit has a text field of its own
  });
});

describe('what a turn changed', () => {
  const now = DOC.replace('**Entry 700:** words', '**Entry 700:** other words').replace(`${entry(710)}\n`, '');
  const shown = (): ChangesView => ({ of: changesOf(DOC, now, blocksOf(now)), at: 0 } as ChangesView);

  it('is framed at its place, with the words that came and the entry that went', async () => {
    const view = await alone(now, shown());
    act(() => { view.goTo(lineOf('- **Entry 700:'), 0); });
    const framed = [...document.querySelectorAll('.md-change')];
    expect(framed).toHaveLength(2);
    expect(framed[0].querySelector('ins')!.textContent).toBe('other');
    expect(framed[0].querySelector('[data-md-from]')!.getAttribute('data-md-from')).toBe(String(lineOf('- **Entry 700:')));
    expect([...framed[1].querySelectorAll('del')].map((d) => d.textContent).join(' ')).toContain('Entry 710:');
    expect(document.querySelectorAll('ins')).toHaveLength(1);
  });

  it('a footnote that says something else is a change under the text, and the footnotes stay', async () => {
    const note = (t: string) => `${DOC.replace('Intro of part 19,', 'Intro of part 19[^a],')}\n[^a]: ${t} note\n`;
    const view = await alone(note('new'), { of: changesOf(note('old'), note('new'), blocksOf(note('new'))), at: 0 } as ChangesView);
    act(() => { view.goToBlock(view.blocks.at(-1)!, 0); });
    expect(document.querySelector('.md-change')!.textContent).toContain('old note');
    expect(document.querySelector('section[data-footnotes]')!.textContent).toContain('new note');
  });

  it('a turn through every entry frames each by itself, the ones near the screen', async () => {
    const all = DOC.replace(/words of/g, 'other words of');
    const view = await alone(all, { of: changesOf(DOC, all, blocksOf(all)), at: 0 } as ChangesView);
    act(() => { view.goTo(lineOf('- **Entry 700:'), 0); });
    const framed = [...document.querySelectorAll('.md-change')];
    expect(framed.length).toBeLessThan(150);
    expect(framed.every((f) => f.querySelectorAll('[data-md-from]').length === 1)).toBe(true);
    const mine = framed.find((f) => f.textContent!.includes('Entry 700:'))!;
    expect(mine.querySelector('ins')!.textContent).toBe('other');
    expect(mine.querySelector('del')).toBeNull();
  });
});

describe('a comment on words that stand twice in their block, and on several blocks', () => {
  it.each([['on the second of two', 1], ['on two blocks', 2]])('%s: its mark comes back at the same words', async (_, count) => {
    await open(DOC.replace('- **Entry 3:** words', '- **Entry 3:** words and again words'));
    const el = block('Entry 3:')!;
    const walk = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    let n = walk.nextNode()!;
    while (!n.nodeValue!.includes('again words')) n = walk.nextNode()!;
    const r = document.createRange();
    r.setStart(n, n.nodeValue!.indexOf('again words') + 6);
    if (count === 1) r.setEnd(n, n.nodeValue!.indexOf('again words') + 11);
    else r.setEnd(block('Entry 4:')!.querySelector('strong')!.firstChild!, 7);
    r.getBoundingClientRect = () => ({ top: 100, bottom: 120, left: 40, right: 200, width: 160, height: 20, x: 40, y: 100, toJSON: () => ({}) });
    window.getSelection()!.removeAllRanges();
    window.getSelection()!.addRange(r);
    fireEvent.mouseUp(el);
    fireEvent.click(await screen.findByTestId('selection-comment-btn'));
    fireEvent.change(screen.getByTestId('selection-comment-input'), { target: { value: 'why' } });
    fireEvent.click(screen.getByTestId('selection-comment-add'));
    const said = () => [...marks].filter(([k]) => /comment/.test(k)).flatMap(([, v]) => [...v] as Range[]);
    await waitFor(() => expect(said()).toHaveLength(count));
    const where = () => said().map((x) => [x.toString().slice(0, 9), x.startOffset]);
    const first = where();
    expect(first[0][1]).toBeGreaterThan(10);
    await find('entry 900:', '1 of 1');
    expect(block('Entry 3:')).toBeUndefined();
    await find('entry 3:', '1 of 1');
    await waitFor(() => expect(where()).toEqual(first));
  });
});

it('is long from where a page drawn whole is felt', () => {
  expect(isLong('x'.repeat(30_000))).toBe(false);
  expect(isLong(DOC)).toBe(true);
});
