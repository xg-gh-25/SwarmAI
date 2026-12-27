/**
 * An outline and a find in the Markdown preview (docs/design/2026-12-27-canvas-review-in-place.md §8):
 * the REAL FileViewer, FileEditorCore and MarkdownRenderer over a small disk. jsdom has no
 * layout, so where something stands is given here; what WebKit and Chromium do with it is
 * the Feature Map walk's part.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, act } from '@testing-library/react';
import FileViewer from '../../../file-viewer/FileViewer';
import { CanvasShown } from '../../../file-viewer/CanvasBeside';
import { ThemeProvider } from '../../../../contexts/ThemeContext';
import { findIn, readShown, textPieces } from '../previewText';

let disk = '';
vi.mock('../../../../services/api', () => ({
  default: {
    get: vi.fn(async (url: string) => (url === '/workspace/file'
      ? { data: { content: disk, revision: disk, encoding: 'utf-8', size: disk.length, readonly: false } }
      : { data: url === '/workspace/file/committed' ? { content: '' } : {} })),
    put: vi.fn(async () => ({ data: { revision: 'r' } })),
  },
}));

vi.mock('mermaid', () => ({ default: {
  initialize: vi.fn(),
  render: vi.fn(async () => ({ svg: '<svg viewBox="0 0 9 9"><text>flow</text></svg>' })),
} }));

const DOC = `---
title: x
---

# Report

A **bold** word here, and [a link](https://x.y).

## Notes

one

\`\`\`sh
# not a heading
\`\`\`

## Notes

two
`;

class FakeHighlight extends Set<AbstractRange> {
  priority = 0;
  constructor(...ranges: AbstractRange[]) { super(ranges); }
}
const marks = new Map<string, FakeHighlight>();
const marked = (name: string) => [...(marks.get(name) ?? [])].map((r) => {
  const live = document.createRange();
  live.setStart(r.startContainer, r.startOffset);
  live.setEnd(r.endContainer, r.endOffset);
  return live.toString();
});

beforeEach(() => {
  disk = DOC;
  marks.clear();
  vi.stubGlobal('CSS', { ...globalThis.CSS, highlights: marks });
  vi.stubGlobal('Highlight', FakeHighlight);
});
afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

const file = { filePath: '/ws/a.md', fileName: 'a.md' };
const ui = (shown = true) => (
  <ThemeProvider>
    <CanvasShown.Provider value={shown}>
      <FileViewer initialFile={file} variant="panel" onClose={vi.fn()} onDirtyChange={vi.fn()} />
    </CanvasShown.Provider>
  </ThemeProvider>
);
async function open(text = DOC) {
  disk = text;
  const view = render(ui());
  await screen.findByTestId('markdown-preview-box');
  await act(async () => {}); // its effects too: the keys are listened to from then on
  return view;
}
const preview = () => screen.getByTestId('markdown-preview-box');
const block = (text: string) => [...preview().querySelectorAll<HTMLElement>('.md-block')].find((b) => b.textContent!.includes(text))!;
const cmdF = () => fireEvent.keyDown(document.activeElement ?? document, { key: 'f', metaKey: true });
const field = () => screen.getByTestId('search-input') as HTMLInputElement;
const count = () => screen.getByTestId('search-bar').querySelector('[role="status"]')!.textContent;
async function find(query: string, says: string) {
  if (!screen.queryByTestId('search-bar')) cmdF();
  fireEvent.change(field(), { target: { value: query } });
  await waitFor(() => expect(count()).toBe(says));
}
/** The agent wrote the file. */
async function rewrite(text: string) {
  disk = text;
  await act(async () => {
    window.dispatchEvent(new CustomEvent('swarm:file-changed', { detail: { path: '/ws/a.md' } }));
    await new Promise((r) => setTimeout(r, 300));
  });
}
/** The view is 800 px high; the heading blocks stand 500 px apart, and move with the scroll. */
function layOut(scrollHeight = 5000) {
  Object.defineProperties(preview(), { clientHeight: { value: 800 }, scrollHeight: { value: scrollHeight } });
  const headings = [...preview().querySelectorAll('[data-md-kind^="h"]')];
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function rect(this: Element) {
    const at = headings.indexOf(this);
    // <html> spans the window: a rect is in CSS px (rectToCssScale)
    const width = this === document.documentElement ? window.innerWidth : 100;
    const top = at < 0 ? 0 : 100 + at * 500 - preview().scrollTop;
    return { top, bottom: this === preview() ? 800 : top + 20, left: 0, right: width, width, height: 20, x: 0, y: top, toJSON: () => ({}) };
  });
  return headings as HTMLElement[];
}
const button = () => screen.getByTestId('preview-outline-button');
/** The headings are read right after the paint. */
const offered = () => screen.findByTestId('preview-outline-button');
const list = () => screen.getByTestId('preview-outline');
const rows = () => screen.getAllByTestId('preview-outline-row');
const key = (k: string) => fireEvent.keyDown(list(), { key: k });

describe('the outline', () => {
  it('lists the headings of the document, not a # in a code block nor the front matter', async () => {
    await open();
    await offered();
    fireEvent.click(button());
    expect(rows().map((r) => r.title)).toEqual(['Report', 'Notes', 'Notes']);
    expect(rows().map((r) => r.style.paddingLeft)).toEqual(['8px', '22px', '22px']);
    expect(document.activeElement).toBe(list());
  });

  it('is offered from three headings on, of levels 1 to 4', async () => {
    await open('# a\n\n## b\n\n##### small\n\n```\n# c\n```\n');
    await act(async () => { await new Promise((r) => setTimeout(r, 50)); });
    expect(screen.queryByTestId('preview-outline-button')).toBeNull();
    await rewrite('# a\n\n## b\n\n#### c\n');
    await waitFor(() => expect(button()).toBeTruthy());
  });

  it('goes to the one that was chosen of two with the same text, and closes', async () => {
    await open();
    await offered();
    const headings = layOut();
    fireEvent.click(button());
    key('ArrowDown');
    key('ArrowDown');
    key('Enter');
    expect(preview().scrollTop).toBe(1100 - 8); // just under the top edge
    expect(document.activeElement).toBe(headings[2]);
    expect(screen.queryByTestId('preview-outline')).toBeNull();
    // and a click on the first of them
    fireEvent.click(button());
    fireEvent.click(rows()[1]);
    expect(preview().scrollTop).toBe(600 - 8);
  });

  it('marks the one being read, while scrolling too', async () => {
    await open();
    await offered();
    layOut();
    preview().scrollTop = 640;
    fireEvent.click(button());
    const here = () => rows().findIndex((r) => r.getAttribute('aria-current') === 'location');
    expect(here()).toBe(1);
    expect(rows()[1].getAttribute('aria-selected')).toBe('true');
    preview().scrollTop = 1200;
    fireEvent.scroll(preview());
    await waitFor(() => expect(here()).toBe(2));
    expect(rows()[2].getAttribute('aria-selected')).toBe('true'); // the keys go on from there
    preview().scrollTop = 40; // still above the first one
    fireEvent.scroll(preview());
    await waitFor(() => expect(here()).toBe(-1));
  });

  it('at the two ends of the document it is the first and the last heading in view', async () => {
    await open();
    await offered();
    layOut(1500);
    fireEvent.click(button());
    const here = () => rows().findIndex((r) => r.getAttribute('aria-current') === 'location');
    expect(here()).toBe(0);
    preview().scrollTop = 700; // as far as it goes: the last one stands at 400
    fireEvent.scroll(preview());
    await waitFor(() => expect(here()).toBe(2));
  });

  it('stands under the find bar when that is open', async () => {
    await open();
    await offered();
    layOut();
    await find('two', '1 of 1');
    fireEvent.click(button());
    fireEvent.click(rows()[1]);
    expect(preview().scrollTop).toBe(600 - 48);
  });

  it('Page Down, Home and End move by keys; a space does not scroll the list', async () => {
    await open(Array.from({ length: 30 }, (_, i) => `## h${i}`).join('\n\n'));
    await offered();
    fireEvent.click(button());
    const active = () => rows().findIndex((r) => r.getAttribute('aria-selected') === 'true');
    const at = active();
    key('PageUp');
    expect(active()).toBe(Math.max(0, at - 10));
    key('Home');
    key('PageDown');
    expect(active()).toBe(10);
    key('End');
    expect(active()).toBe(29);
    expect(fireEvent.keyDown(list(), { key: ' ' })).toBe(false); // prevented
    expect(active()).toBe(29);
  });

  it('Escape closes it and nothing else, the focus back on its button; so does the button', async () => {
    await open();
    await offered();
    fireEvent.click(button());
    key('Escape');
    expect(screen.queryByTestId('preview-outline')).toBeNull();
    expect(document.activeElement).toBe(button());
    expect(preview()).toBeTruthy();
    fireEvent.click(button());
    fireEvent.click(button());
    expect(screen.queryByTestId('preview-outline')).toBeNull();
  });

  it('closes when the focus goes elsewhere, and leaves it there', async () => {
    await open();
    await offered();
    fireEvent.click(button());
    cmdF();
    await waitFor(() => expect(screen.queryByTestId('preview-outline')).toBeNull());
    expect(document.activeElement).toBe(field());
  });
});

describe('find in the preview', () => {
  it('finds across bold and links, whatever the case, and marks it without touching the page', async () => {
    await open();
    const changes: MutationRecord[] = [];
    const watch = new MutationObserver((m) => changes.push(...m));
    watch.observe(preview(), { childList: true, characterData: true, attributes: true, subtree: true });
    await find('BOLD word', '1 of 1');
    expect(marked('swarm-find')).toEqual(['bold word']);
    expect(marked('swarm-find-current')).toEqual(['bold word']);
    await find('and a link.', '1 of 1');
    changes.push(...watch.takeRecords());
    expect(changes).toEqual([]);
  });

  it('never finds across two blocks', async () => {
    await open('alpha beta\n\ngamma delta\n\n- one\n- two\n\n| x | y |\n|---|---|\n| p | q |\n');
    await find('gamma delta', '1 of 1');
    for (const q of ['beta gamma', 'betagamma', 'one two', 'onetwo', 'p q', 'pq']) {
      await find(q, '0 of 0');
      await find('gamma delta', '1 of 1');
    }
  });

  it('a line that wraps in the source is one line; Chinese is found; the app\'s own words are not', async () => {
    await open('first line\nsecond line\n\n每周的中文周报\n\n```sh\necho hi\n```\n');
    await find('line second', '1 of 1');
    await find('中文', '1 of 1');
    await find('copy', '0 of 0'); // the code block's button
    await find('echo', '1 of 1');
  });

  it('next and previous go round', async () => {
    await open('one **a** two a three a');
    await find('a', '1 of 3');
    const press = (shiftKey = false) => fireEvent.keyDown(field(), { key: 'Enter', shiftKey });
    press(true);
    expect(count()).toBe('3 of 3');
    press();
    expect(count()).toBe('1 of 3');
    press();
    expect(count()).toBe('2 of 3');
    expect((marks.get('swarm-find-current')!.values().next().value as Range).startContainer.textContent).toBe(' two a three a');
    expect(marks.get('swarm-find-current')!.priority).toBe(1);
  });

  it('Enter before typing paused finds what was typed first', async () => {
    await open('word word word');
    cmdF();
    fireEvent.change(field(), { target: { value: 'word' } });
    fireEvent.keyDown(field(), { key: 'Enter' });
    expect(count()).toBe('1 of 3');
  });

  it('Enter that ends an input-method composition is not "next"', async () => {
    await open('中文 中文');
    await find('中文', '1 of 2');
    fireEvent.keyDown(field(), { key: 'Enter', keyCode: 229 });
    expect(count()).toBe('1 of 2');
  });

  it('counts again when the document changed, and stays where it was', async () => {
    await open('cat\n\ncat\n\ncat');
    await find('cat', '1 of 3');
    fireEvent.keyDown(field(), { key: 'Enter' });
    expect(count()).toBe('2 of 3');
    await rewrite('cat\n\ncat\n\ndog\n\ncat cat');
    await waitFor(() => expect(count()).toBe('2 of 4'));
    await rewrite('cat');
    await waitFor(() => expect(count()).toBe('1 of 1'));
    expect(marked('swarm-find')).toEqual(['cat']);
  });

  it('goes on in a document that grew too long to be drawn, and back', async () => {
    await open('cat');
    await find('cat', '1 of 1');
    await rewrite('cat\n'.repeat(30_000));
    expect(screen.getByTestId('large-preview-fallback')).toBeTruthy();
    await waitFor(() => expect(count()).toBe('1 of 30000'));
    await rewrite('cat cat');
    await waitFor(() => expect(count()).toBe('1 of 2'));
  });

  it('reads again what was drawn late (a code block that got its colours)', async () => {
    await open('```sh\ncat cat\n```\n');
    await find('cat', '1 of 2');
    preview().querySelector('code')!.innerHTML = '<span>cat</span> <span>cat</span>\n';
    await waitFor(() => expect([...marks.get('swarm-find')!].every((r) => r.startContainer.isConnected)).toBe(true));
    expect(marked('swarm-find')).toEqual(['cat', 'cat']);
  });

  it('counts and steps where the engine has no Custom Highlight', async () => {
    vi.stubGlobal('CSS', {});
    vi.stubGlobal('Highlight', undefined);
    await open('a b a');
    await find('a', '1 of 2');
    fireEvent.keyDown(field(), { key: 'Enter' });
    expect(count()).toBe('2 of 2');
  });

  it('Escape closes it: no marks, the focus on the part that was found', async () => {
    await open();
    await find('two', '1 of 1');
    fireEvent.keyDown(field(), { key: 'Escape' });
    expect(screen.queryByTestId('search-bar')).toBeNull();
    expect([...marks.keys()].filter((k) => k.startsWith('swarm-find'))).toEqual([]);
    expect(document.activeElement).toBe(block('two'));
  });

  it('closed with nothing found, the focus is where it was, or in the file', async () => {
    await open();
    act(() => block('one').focus());
    await find('nowhere', '0 of 0');
    fireEvent.keyDown(field(), { key: 'Escape' });
    expect(document.activeElement).toBe(block('one'));
    act(() => block('one').blur());
    await find('nowhere', '0 of 0');
    fireEvent.keyDown(field(), { key: 'Escape' });
    expect(document.activeElement).toBe(screen.getByTestId('file-editor-core'));
  });

  it('reads a diagram\'s words once, also while it is opened over the page, which then has the keys', async () => {
    await open('A flow.\n\n```mermaid\ngraph TD\n```\n');
    await waitFor(() => expect(preview().querySelector('svg')).not.toBeNull());
    await find('flow', '1 of 2');
    fireEvent.click(screen.getByTitle('View fullscreen'));
    expect(preview().querySelectorAll('svg text')).toHaveLength(2);
    await find('a flow', '1 of 1'); // read again
    await find('flow', '1 of 2');
    fireEvent.keyDown(field(), { key: 'Escape' }); // the diagram on top first
    expect(preview().querySelectorAll('svg text')).toHaveLength(1);
    fireEvent.keyDown(field(), { key: 'Escape' });
    fireEvent.click(screen.getByTitle('View fullscreen'));
    cmdF();
    expect(screen.queryByTestId('search-bar')).toBeNull();
  });

  it('closed after the person went on by the outline, they stay there', async () => {
    await open();
    await offered();
    const headings = layOut();
    await find('two', '1 of 1');
    fireEvent.click(button());
    fireEvent.click(rows()[1]);
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    expect(screen.queryByTestId('search-bar')).toBeNull();
    expect(document.activeElement).toBe(headings[1]);
  });

  it('a view without a find has no bar; it is there again when they come back', async () => {
    await open();
    await find('two', '1 of 1');
    fireEvent.click(screen.getByTestId('editor-view-source'));
    fireEvent.change(screen.getByTestId('file-editor-textarea'), { target: { value: `${DOC}\ntwo` } });
    fireEvent.click(screen.getByTestId('editor-view-changes'));
    expect(screen.queryByTestId('search-bar')).toBeNull();
    fireEvent.click(screen.getByTestId('editor-view-preview'));
    await waitFor(() => expect(count()).toBe('1 of 2'));
  });

  it('the bar of Edit does not stand over a picture', async () => {
    render(<FileViewer initialFile={{ filePath: '/ws/a.svg', fileName: 'a.svg' }} variant="panel" onClose={vi.fn()} />);
    fireEvent.click(await screen.findByTestId('editor-view-source'));
    cmdF();
    expect(screen.getByTestId('search-bar')).toBeTruthy();
    fireEvent.click(screen.getByTestId('editor-view-preview'));
    expect(screen.queryByTestId('search-bar')).toBeNull();
  });

  it('the word goes along to Edit and back', async () => {
    await open('# a\n\n**a** b');
    await find('a b', '1 of 1');
    fireEvent.click(screen.getByTestId('editor-view-source'));
    expect(count()).toBe('0 of 0'); // the source says `**a** b`
    fireEvent.click(screen.getByTestId('editor-view-preview'));
    await waitFor(() => expect(count()).toBe('1 of 1'));
  });
});

describe('who gets Cmd+F', () => {
  it('not a Canvas that is folded, nor an editor under a dialog', async () => {
    const { rerender } = await open();
    rerender(ui(false));
    cmdF();
    expect(screen.queryByTestId('search-bar')).toBeNull();
    rerender(ui(true));
    const dialog = document.body.appendChild(document.createElement('div'));
    dialog.setAttribute('aria-modal', 'true');
    cmdF();
    expect(screen.queryByTestId('search-bar')).toBeNull();
    dialog.remove();
    cmdF();
    expect(screen.getByTestId('search-bar')).toBeTruthy();
  });

  it('Ctrl+F in a terminal stays the terminal\'s', async () => {
    await open();
    const terminal = document.body.appendChild(document.createElement('div'));
    terminal.className = 'xterm';
    fireEvent.keyDown(terminal, { key: 'f', ctrlKey: true });
    expect(screen.queryByTestId('search-bar')).toBeNull();
    terminal.remove();
    fireEvent.keyDown(document.body, { key: 'f', ctrlKey: true });
    expect(screen.getByTestId('search-bar')).toBeTruthy();
  });

  it('nor does it take a Mac\'s Ctrl+F (one character on) from a text field elsewhere', async () => {
    await open();
    const chat = document.body.appendChild(document.createElement('textarea'));
    vi.spyOn(navigator, 'userAgent', 'get').mockReturnValue('Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)');
    vi.spyOn(navigator, 'platform', 'get').mockReturnValue('MacIntel');
    fireEvent.keyDown(chat, { key: 'f', ctrlKey: true });
    expect(screen.queryByTestId('search-bar')).toBeNull();
    fireEvent.keyDown(chat, { key: 'f', metaKey: true });
    expect(screen.getByTestId('search-bar')).toBeTruthy();
    chat.remove();
  });

  it('pressed again, it goes back to the field', async () => {
    await open();
    await find('two', '1 of 1');
    act(() => block('two').focus());
    cmdF();
    expect(document.activeElement).toBe(field());
  });

  it('a block\'s box closes the find and keeps the keys; the outline waits until it is left', async () => {
    await open();
    await find('two', '1 of 1');
    fireEvent.doubleClick(block('two').querySelector('p')!);
    const box = screen.getByTestId('block-edit-input');
    expect(screen.queryByTestId('search-bar')).toBeNull();
    expect(document.activeElement).toBe(box);
    cmdF();
    expect(screen.queryByTestId('search-bar')).toBeNull();
    expect((button() as HTMLButtonElement).disabled).toBe(true);
    fireEvent.keyDown(box, { key: 'Escape' });
    expect((button() as HTMLButtonElement).disabled).toBe(false);
  });
});

describe('the text to search', () => {
  it('takes a query as it is written, and one of only spaces as none', () => {
    expect(findIn('a.b axb (c)', 'a.b')).toEqual([[0, 3]]);
    expect(findIn('a.b axb (c)', '(C)')).toEqual([[8, 11]]);
    expect(findIn('a b', '  ')).toEqual([]);
    expect(findIn('aaaa', 'aa')).toEqual([[0, 2], [2, 4]]);
  });

  it('leaves out the name an icon is written with', () => {
    const root = document.createElement('div');
    root.innerHTML = '<p>go <span class="material-symbols-outlined icon-sm">check</span>on</p>';
    expect(readShown(root).text).not.toContain('check');
    expect(findIn(readShown(root).text, 'go on')).toHaveLength(1);
  });

  it('reads and searches a text of 400 KB whole', () => {
    const root = document.createElement('div');
    for (let i = 0; i < 4000; i++) root.appendChild(document.createElement('p')).textContent = `line ${i} ${'x'.repeat(90)} 中文`;
    const shown = readShown(root);
    expect(shown.text.length).toBeGreaterThan(400_000);
    expect(findIn(shown.text, '中文')).toHaveLength(4000);
  });

  it('a long plain text is drawn in pieces, cut after a line, nothing lost', () => {
    const text = Array.from({ length: 500 }, (_, i) => `line ${i}`).join('\n');
    const pieces = textPieces(text, 100);
    expect(pieces.length).toBeGreaterThan(10);
    expect(pieces.join('')).toBe(text);
    expect(pieces.slice(0, -1).every((p) => p.endsWith('\n'))).toBe(true);
    expect(textPieces('')).toEqual([]);
  });
});
