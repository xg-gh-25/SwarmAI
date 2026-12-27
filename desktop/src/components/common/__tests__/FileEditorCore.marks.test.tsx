/**
 * FileEditorCore — what is drawn over and under the transparent text box carries the same
 * text and scrolls with it.
 *
 * Bugs: `<` was drawn as `&lt;` (the text was escaped before a highlighter that escapes it
 * itself), so the caret and the letters parted; the search marks held only the matching
 * lines, so a wrapped line above moved them; the search and changed-line marks did not
 * scroll with the text.
 */
import { describe, it, expect, vi, beforeAll } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';
import FileEditorCore, { matchParts } from '../FileEditorCore';
import { findAllMatches } from '../FileEditorModal';
import { loadHighlighter } from '../../../utils/lazyLibs';

let disk = '';
vi.mock('../../../services/api', () => ({
  default: {
    get: vi.fn(async (url: string) => ({ data: url === '/workspace/file' ? { content: disk } : {} })),
    put: vi.fn(), post: vi.fn(),
  },
}));

beforeAll(async () => { await loadHighlighter(); });

const show = (content: string) => render(
  <FileEditorCore filePath="a.ts" fileName="a.ts" workspaceId="" initialContent={content} variant="panel"
    onSave={vi.fn()} onClose={vi.fn()} />,
);

describe('the coloured text is the text', () => {
  it('draws <, > and & as themselves', async () => {
    const code = 'if (a < b && c > d) { x = "&lt;"; }';
    show(code);
    const layer = screen.getByTestId('editor-highlight-layer');
    await waitFor(() => expect(layer.querySelector('span')).not.toBeNull());
    expect(layer.textContent).toBe(`${code}\n`);
  });
});

describe('search marks', () => {
  const text = 'first line\nabc find me\nlast, find it';

  it('hold all the text up to the last hit, so rows wrap alike', async () => {
    show(text);
    fireEvent.keyDown(document, { key: 'f', metaKey: true });
    fireEvent.change(await screen.findByTestId('search-input'), { target: { value: 'find' } });
    const marks = screen.getByTestId('search-marks');
    expect(marks.textContent).toBe('first line\nabc find me\nlast, find');
    expect(Array.from(marks.querySelectorAll('mark'), (m) => m.textContent)).toEqual(['find', 'find']);
    expect(marks.querySelector('mark')!.dataset.testid).toBe('current-search-match');
  });

  it('start where the text is scrolled to and follow it', async () => {
    show(text);
    const ta = screen.getByTestId('file-editor-textarea');
    fireEvent.keyDown(document, { key: 'f', metaKey: true });
    fireEvent.change(await screen.findByTestId('search-input'), { target: { value: 'find' } });
    ta.scrollTop = 120;
    fireEvent.scroll(ta);
    expect(screen.getByTestId('search-marks').scrollTop).toBe(120);
  });

  it('matchParts cuts at every hit', () => {
    expect(matchParts('aXbX', findAllMatches('aXbX', 'x'))).toEqual([
      { text: 'a' }, { text: 'X', match: 0 }, { text: 'b' }, { text: 'X', match: 1 },
    ]);
  });
});

describe('changed-line marks', () => {
  it('appear at the current scroll position and follow it', async () => {
    show('one\ntwo\nthree');
    const ta = screen.getByTestId('file-editor-textarea');
    ta.scrollTop = 80;
    disk = 'one\nTWO\nthree';
    act(() => { window.dispatchEvent(new CustomEvent('swarm:file-changed', { detail: { path: 'a.ts' } })); });
    const box = (await screen.findByTestId('changed-line', {}, { timeout: 4000 })).parentElement!;
    expect(box.scrollTop).toBe(80);
    ta.scrollTop = 30;
    fireEvent.scroll(ta);
    expect(box.scrollTop).toBe(30);
  });
});
