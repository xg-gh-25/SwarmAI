/**
 * The Edit view of a long file: what the editor round it (save, find, comments, reload) counts on.
 *
 * Methodology: the REAL LongTextEditor, driven as CodeMirror's own user would (its view's
 * transactions), since jsdom has no layout and no typing; and through the REAL FileEditorCore
 * for save, find and comments. How fast it is and how it wraps: scripts/canvas-large-files.
 *
 * Questions: is the text told back exactly as it is, \r and all; does a text from outside keep
 * what the person can undo; is nothing told back that they did not type; are the places marked
 * that find names; does a line number open its comment; can a read-only file be typed in?
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { EditorView } from '@codemirror/view';
import { redo, undo } from '@codemirror/commands';
import { createRef } from 'react';
import LongTextEditor, { type LongText } from '../LongTextEditor';
import FileEditorCore from '../../FileEditorCore';
import { HIGHLIGHT_MAX_CHARS } from '../../editorLimits';
import { coloursOf } from '../colours';
import hljs from 'highlight.js';

vi.mock('../../../../services/api', () => ({
  default: { get: vi.fn().mockResolvedValue({ data: {} }), put: vi.fn(), post: vi.fn() },
}));

beforeEach(() => {
  // CodeMirror measures text with a range
  Range.prototype.getClientRects = () => [] as unknown as DOMRectList;
  Range.prototype.getBoundingClientRect = () => new DOMRect();
});
afterEach(() => { vi.restoreAllMocks(); });

const cm = () => EditorView.findFromDOM(screen.getByTestId('long-text-content'))!;
const text = () => cm().state.doc.toString();
const type = (at: number, insert: string) => act(() => { cm().dispatch({ changes: { from: at, insert }, selection: { anchor: at + insert.length }, userEvent: 'input.type' }); });

describe('the text', () => {
  it('is told back as it is: an empty last line, a tab, a \\r in a line, a line separator that is none here', () => {
    const onChange = vi.fn();
    const value = 'one\n\tt\rwo\n\u2028three\n';
    render(<LongTextEditor value={value} label="t" onChange={onChange} />);
    type(3, '!');
    expect(onChange).toHaveBeenCalledExactlyOnceWith('one!\n\tt\rwo\n\u2028three\n');
    act(() => { undo(cm()); });
    expect(onChange).toHaveBeenLastCalledWith(value);
    act(() => { redo(cm()); });
    expect(onChange).toHaveBeenLastCalledWith('one!\n\tt\rwo\n\u2028three\n');
  });

  it('of a file with Windows line ends keeps them, also in lines that are added', () => {
    const onChange = vi.fn();
    const onSelect = vi.fn();
    const value = 'one\r\na cat\r\nthree\r\n';
    const ui = (v: string, found: [number, number][] = [[7, 10]]) => (
      <LongTextEditor value={v} label="t" onChange={onChange} onSelect={onSelect} marks={{ found, at: 0, comment: null, changed: new Set() }} />
    );
    const { rerender } = render(ui(value));
    expect(screen.getByTestId('current-search-match').textContent).toBe('cat');
    act(() => { cm().dispatch({ selection: { anchor: 6, head: 9 } }); });
    fireEvent.keyUp(screen.getByTestId('long-text-content'), { key: 'Shift' });
    expect(onSelect).toHaveBeenLastCalledWith(7, 10, 'cat', [2, 2]);
    type(3, '!\nnew'); // at the end of the first line
    expect(onChange).toHaveBeenLastCalledWith('one!\r\nnew\r\na cat\r\nthree\r\n');
    act(() => { undo(cm()); });
    expect(onChange).toHaveBeenLastCalledWith(value);
    onChange.mockClear();
    rerender(ui('zero\n' + value, [[12, 15]])); // one line of it ends otherwise
    expect(screen.getByTestId('current-search-match').textContent).toBe('cat');
    expect(onChange).not.toHaveBeenCalled();
  });

  it('with both kinds of line ends has each where it was, and back again after an undo', () => {
    const onChange = vi.fn();
    const value = 'a\nb\r\nc\nd\r\ne\nf\n';
    render(<LongTextEditor value={value} label="t" onChange={onChange} />);
    type(2, 'x');
    expect(onChange).toHaveBeenLastCalledWith('a\nxb\r\nc\nd\r\ne\nf\n');
    act(() => { undo(cm()); });
    expect(onChange).toHaveBeenLastCalledWith(value);
    type(3, '\nnew');
    expect(onChange).toHaveBeenLastCalledWith('a\nb\nnew\r\nc\nd\r\ne\nf\n');
    act(() => { cm().dispatch({ changes: { from: 0, to: 4 } }); });
    expect(onChange).toHaveBeenLastCalledWith('new\r\nc\nd\r\ne\nf\n');
  });

  it('another one from outside is not told back and moves no caret; what was typed before it is not undone into it', () => {
    const onChange = vi.fn();
    const ui = (value: string) => <LongTextEditor value={value} label="t" onChange={onChange} />;
    const { rerender } = render(ui('alpha\nbeta\ngamma\n'));
    type(16, '!');
    onChange.mockClear();
    rerender(ui('new\nalpha\nbeta\ngamma!\n'));
    expect(text()).toBe('new\nalpha\nbeta\ngamma!\n');
    expect(cm().state.selection.main.head).toBe(21);
    expect(onChange).not.toHaveBeenCalled();
    act(() => { undo(cm()); });
    expect(text()).toBe('new\nalpha\nbeta\ngamma!\n');
    type(3, '?');
    act(() => { undo(cm()); });
    expect(onChange).toHaveBeenLastCalledWith('new\nalpha\nbeta\ngamma!\n');
  });

  it('has the keys of a text box: Enter puts in a line end and nothing else, and no key moves or copies a line', () => {
    render(<LongTextEditor value={'all:\n\tgcc a.c  -o a\nx'} label="t" />);
    const key = (k: string, more = {}) => fireEvent.keyDown(screen.getByTestId('long-text-content'), { key: k, code: k, keyCode: { Enter: 13, ArrowUp: 38 }[k], ...more });
    act(() => { cm().dispatch({ selection: { anchor: 13 } }); });
    key('Enter');
    expect(text()).toBe('all:\n\tgcc a.c\n  -o a\nx');
    key('ArrowUp', { altKey: true });
    key('Enter', { ctrlKey: true });
    expect(text()).toBe('all:\n\tgcc a.c\n  -o a\nx');
  });

  it('a file dropped on it is not put in: it goes on to the chat', () => {
    const heard = vi.fn();
    render(<div onDrop={heard}><LongTextEditor value={'one\n'} label="t" /></div>);
    const read = vi.spyOn(FileReader.prototype, 'readAsText');
    fireEvent.drop(screen.getByTestId('long-text-content'), { dataTransfer: { files: [new File(['other'], 'a.md')], types: ['Files'], getData: () => '' } });
    expect(read).not.toHaveBeenCalled();
    expect(heard).toHaveBeenCalledOnce();
  });

  it('takes no typing when it is read-only', () => {
    render(<LongTextEditor value="one" readOnly label="t" />);
    expect(cm().state.readOnly).toBe(true);
    expect(screen.getByTestId('long-text-content')).toHaveAttribute('aria-readonly', 'true');
  });
});

describe('what it is told to mark', () => {
  it('the places found, the current one, a comment and changed lines', () => {
    render(<LongTextEditor value={'a cat\nno\na cat\n'} label="t" marks={{ found: [[2, 5], [11, 14]], at: 1, comment: [6, 8], changed: new Set([2]) }} />);
    const el = screen.getByTestId('long-text-content');
    expect([...el.querySelectorAll('.long-text-found, .long-text-found-at')].map((m) => m.className)).toEqual(['long-text-found', 'long-text-found-at']);
    expect(screen.getByTestId('comment-selection-mark').textContent).toBe('no');
    expect(screen.getByTestId('changed-line').textContent).toBe('no');
  });

  it('line numbers are right and take a press only in review', () => {
    const onLine = vi.fn();
    const mark = () => ({ tone: 'none' as const, title: 'Comment', label: 'Comment on it' });
    const { rerender } = render(<LongTextEditor value={'a\nb\nc'} label="t" onLine={onLine} />);
    const numbers = () => [...document.querySelectorAll<HTMLElement>('.long-text-number')].filter((n) => n.closest<HTMLElement>('.cm-gutterElement')!.style.visibility !== 'hidden');
    expect(numbers().map((n) => n.textContent)).toEqual(['1', '2', '3']);
    fireEvent.click(numbers()[1]);
    expect(onLine).not.toHaveBeenCalled();
    rerender(<LongTextEditor value={'a\nb\nc'} label="t" onLine={onLine} lineMark={mark} />);
    expect(screen.getAllByRole('button', { name: 'Comment on it' })).toHaveLength(3);
  });

  it('says where a place is by its line', () => {
    const handle = createRef<LongText>();
    render(<LongTextEditor value={'a\nb\nc'} label="t" handle={handle} />);
    expect(handle.current!.besideLine(3)!.anchor.className).toContain('cm-gutters');
    expect(handle.current!.besideLine(4)).toBeNull();
    expect(handle.current!.rectOf(0, 5)).not.toBeNull(); // also where nothing of it is drawn
  });
});

describe('the colours', () => {
  it('stand where highlight.js puts them, one in another, whatever letters the text has', () => {
    const code = 'const a = `x${b && "<i>"}` + \'&amp;\'; // <done>\n/* two\nlines */\n';
    const { value } = hljs.highlight(code, { language: 'typescript' });
    const page = document.createElement('pre');
    page.innerHTML = value;
    expect(page.textContent).toBe(code);
    expect(coloursOf(value).map((c) => [c.name, code.slice(c.from, c.to)]))
      .toEqual([...page.querySelectorAll('span')].map((x) => [x.className, x.textContent]));
  });

  it('come when the text is there, move with what is typed and are read again after it', async () => {
    render(<LongTextEditor value={'let a = 1;\nlet b = 2;\n'} language="typescript" label="t" />);
    const words = () => [...document.querySelectorAll('.hljs-keyword, .hljs-number')].map((x) => x.textContent);
    await waitFor(() => expect(words()).toEqual(['let', '1', 'let', '2']));
    type(0, '\n');
    expect(words()).toEqual(['let', '1', 'let', '2']);
    type(0, 'const c = 3;');
    await waitFor(() => expect(words()).toEqual(['const', '3', 'let', '1', 'let', '2']));
  });

  it('are not read for a text that would hold up the page', async () => {
    const read = vi.spyOn(hljs, 'highlight');
    render(<LongTextEditor value={'let a = 1;\n'.repeat(HIGHLIGHT_MAX_CHARS / 10)} language="typescript" label="t" />);
    await act(async () => { await new Promise((r) => setTimeout(r, 60)); });
    expect(read).not.toHaveBeenCalled();
    expect(document.querySelector('.hljs-keyword')).toBeNull();
  });
});

describe('in the Canvas', () => {
  const LONG = Array.from({ length: HIGHLIGHT_MAX_CHARS / 20 }, (_, i) => `const line_${i + 1} = "some words";`).join('\n');
  const core = (more: Partial<React.ComponentProps<typeof FileEditorCore>> = {}) => (
    <FileEditorCore workspaceId="" filePath="/ws/a.ts" fileName="a.ts" initialContent={LONG} onSave={vi.fn().mockResolvedValue(undefined)} onClose={vi.fn()} {...more} />
  );

  it('⌘S saves the text with what was typed far down', async () => {
    const onSave = vi.fn().mockResolvedValue(undefined);
    render(core({ onSave }));
    await screen.findByTestId('long-text');
    const at = LONG.indexOf('const line_4000 ');
    type(at, '// ');
    fireEvent.keyDown(screen.getByTestId('long-text-content'), { key: 's', metaKey: true });
    await waitFor(() => expect(onSave).toHaveBeenCalled());
    expect(onSave.mock.calls[0][0]).toBe(`${LONG.slice(0, at)}// ${LONG.slice(at)}`);
  });

  it('a selection far down is quoted with its lines', async () => {
    const heard: string[] = [];
    const hear = (e: Event) => { const d = (e as CustomEvent).detail; heard.push(d.text); d.outcome = 'sent'; };
    window.addEventListener('swarm:inject-chat-input', hear);
    render(core());
    await screen.findByTestId('long-text');
    cm().coordsAtPos = () => ({ top: 10, bottom: 20, left: 5, right: 5 });
    const at = LONG.indexOf('line_4000 ');
    act(() => { cm().dispatch({ selection: { anchor: at, head: at + 9 } }); });
    fireEvent.keyUp(screen.getByTestId('long-text-content'), { key: 'Shift' });
    fireEvent.click(await screen.findByTestId('selection-attach-btn'));
    window.removeEventListener('swarm:inject-chat-input', hear);
    expect(heard[0]).toMatch(/^From `\/ws\/a\.ts` line 4000:\n> line_4000/);
  });

  it('in review, a pressed line number opens the comment on that line', async () => {
    render(core());
    fireEvent.click(screen.getByTestId('review-mode-toggle'));
    await screen.findByTestId('long-text');
    const n = [...document.querySelectorAll<HTMLElement>('.long-text-number')].find((x) => x.textContent === '7')!;
    const block = cm().lineBlockAt(cm().state.doc.line(7).from);
    vi.spyOn(cm(), 'lineBlockAtHeight').mockReturnValue(block);
    fireEvent.mouseDown(n);
    fireEvent.click(n);
    expect((await screen.findByTestId('comment-box-quote')).textContent).toBe('const line_7 = "some words";');
  });
});

describe('a line of a million characters is never put on the page whole', () => {
  it('not when the height it is thought to have is far from the space that stands for its rest', () => {
    render(<LongTextEditor value={'x'.repeat(100_000)} label="t" />);
    const state = (cm() as unknown as { viewState: { gapSize: (...a: unknown[]) => number } }).viewState;
    // the library's own; when it is gone, LongTextEditor's `sizeSpaces` does nothing any more
    expect(state.gapSize).toBeTypeOf('function');
    const line = { from: 0, to: 1_000_000, length: 1_000_000, height: 300_000 };
    const structure = { total: 1_000_000, ranges: [{ from: 0, to: 1_000_000 }] };
    const size = (space: number) => state.gapSize(line, 10_000, 1_000_000, structure, [{ from: 10_000, to: 1_000_000, size: space, displaySize: space }]);
    // as it was right after an Enter: 540,000 px of space in a line guessed at 300,000 (that gave -24 million),
    // the other way (+20 million), and near enough for the text to stand beside the view (445,500)
    for (const space of [540_000, 90_000, 295_500]) expect(size(space)).toBeCloseTo(297_000, 0);
  });

  it('nor when the caret is in it and it is out of view', () => {
    const onChange = vi.fn();
    const long = Array.from({ length: 20_000 }, (_, i) => `w${i}`).join(' ');
    const value = `${'short\n'.repeat(3000)}${long}\nend`;
    render(<LongTextEditor value={value} label="t" onChange={onChange} />);
    const at = value.indexOf('w9999 ');
    act(() => { cm().dispatch({ selection: { anchor: at } }); });
    const lines = () => [...screen.getByTestId('long-text-content').querySelectorAll('.cm-line')].map((l) => l.textContent!);
    const mine = lines().filter((l) => l !== 'short');
    expect(mine).toEqual([value.slice(at - 10, at + 10)]);
    act(() => { cm().dispatch({ selection: { anchor: at, head: at + 50_000 } }); });
    expect(lines().filter((l) => l !== 'short').map((l) => l.length)).toEqual([40]);
    type(at, 'Z');
    expect(onChange).toHaveBeenLastCalledWith(`${value.slice(0, at)}Z${value.slice(at)}`);
    expect(Math.max(...lines().map((l) => l.length))).toBeLessThan(50);
    act(() => { cm().dispatch({ selection: { anchor: 0 } }); });
    expect(lines().every((l) => l === 'short')).toBe(true);
  });
});
