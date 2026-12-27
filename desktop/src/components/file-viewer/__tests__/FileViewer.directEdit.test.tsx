/**
 * Direct edits in the Markdown preview (docs/design/2026-12-27-canvas-review-in-place.md §5):
 * a double click turns a block into its source, leaving it saves exactly its lines, and no
 * newer version is ever overwritten.
 *
 * The REAL FileViewer, FileEditorCore and MarkdownRenderer over a small disk that checks
 * revisions like the backend.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, act } from '@testing-library/react';
import FileViewer from '../FileViewer';
import { HIGHLIGHT_MAX_CHARS } from '../../common/editorLimits';
import { ToastContext } from '../../../contexts/ToastContext';

let disk = '';
let readonly = false;
let refuse: Error | null = null;
let gone = false; // deleted on disk
let hold: Promise<void> | null = null; // the save waits for it
const puts: string[] = [];
const putPaths: string[] = [];
const rev = (s: string) => `rev(${s})`;
vi.mock('../../../services/api', () => ({
  default: {
    get: vi.fn(async (url: string) => {
      if (url === '/workspace/file' && gone) throw Object.assign(new Error('not found'), { statusCode: 404 });
      if (url === '/workspace/file') return { data: { content: disk, revision: rev(disk), encoding: 'utf-8', size: disk.length, readonly } };
      if (url === '/workspace/file/committed') return { data: { content: '' } };
      return { data: {} };
    }),
    put: vi.fn(async (_url: string, body: { content: string; expected_revision?: string }, config: { params: { path: string } }) => {
      if (refuse) throw refuse;
      if (hold) await hold;
      if (body.expected_revision !== (gone ? '' : rev(disk))) throw Object.assign(new Error('changed_on_disk'), { statusCode: 409, detail: 'changed_on_disk' });
      disk = body.content;
      puts.push(body.content);
      putPaths.push(config.params.path);
      return { data: { revision: rev(disk) } };
    }),
  },
}));

const DOC = `---
title: x
---

# Title

First paragraph with a wrod in it.

- one
- two

Second **paragraph** here.

\`\`\`sh
# code
\`\`\`
`;
const P1 = 'First paragraph with a wrod in it.';
const P1_FIXED = 'First paragraph with a word in it.';

beforeEach(() => {
  disk = DOC; readonly = false; refuse = null; gone = false; hold = null; puts.length = 0; putPaths.length = 0;
  vi.spyOn(console, 'error').mockImplementation(() => {});
});
afterEach(() => { vi.useRealTimers(); window.getSelection()?.removeAllRanges(); });

const props = { onClose: vi.fn(), variant: 'panel' as const, onDirtyChange: vi.fn() };
const file = { filePath: '/ws/a.md', fileName: 'a.md' };
async function open(extra: Partial<React.ComponentProps<typeof FileViewer>> = {}) {
  props.onClose.mockClear(); props.onDirtyChange.mockClear();
  const view = render(<FileViewer initialFile={file} {...props} {...extra} />);
  await screen.findByTestId('markdown-preview-box');
  return { ...view, again: (more: Partial<React.ComponentProps<typeof FileViewer>>) => view.rerender(<FileViewer initialFile={file} {...props} {...extra} {...more} />) };
}
const preview = () => screen.getByTestId('markdown-preview-box');
const block = (text: string) => [...preview().querySelectorAll<HTMLElement>('.md-block')].find((b) => b.textContent!.includes(text))!;
const box = () => screen.getByTestId('block-edit-input') as HTMLTextAreaElement;
const noBox = () => expect(screen.queryByTestId('block-edit-input')).toBeNull();
/** Focus goes elsewhere: a real blur, not only its event. */
const leave = () => act(() => box().blur());
const type = (value: string) => fireEvent.change(box(), { target: { value } });
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });

/** Select *text* as the pointer would: the range, then the mouse release over it. */
function select(text: string, from: Node = preview()) {
  const walk = document.createTreeWalker(from, NodeFilter.SHOW_TEXT);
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
const doubleClick = (word: string, inBlock?: string) => fireEvent.doubleClick(select(word, inBlock ? block(inBlock) : undefined));
/** The agent wrote the file: what the disk holds now, and the app is told. */
async function rewrite(text: string) {
  disk = text;
  await act(async () => {
    window.dispatchEvent(new CustomEvent('swarm:file-changed', { detail: { path: '/ws/a.md' } }));
    await new Promise((r) => setTimeout(r, 300));
  });
}
const question = () => screen.findByTestId('unsaved-warning-overwrite');

describe('editing a block where it is read', () => {
  it('a double click shows the block\'s exact source, the word selected, and saves only its lines', async () => {
    await open();
    doubleClick('wrod');
    expect(box().value).toBe(P1);
    expect(document.activeElement).toBe(box());
    expect(box().value.slice(box().selectionStart, box().selectionEnd)).toBe('wrod');
    expect(block('First').hidden).toBe(true);
    type(P1_FIXED);
    leave();
    noBox();
    await waitFor(() => expect(disk).toBe(DOC.replace(P1, P1_FIXED)));
    expect(block('First').textContent).toBe(P1_FIXED);
    expect(puts).toHaveLength(1);
  });

  it('a list opens whole, with its marks; a fence with its fence', async () => {
    await open();
    doubleClick('two');
    expect(box().value).toBe('- one\n- two');
    fireEvent.keyDown(box(), { key: 'Escape' });
    fireEvent.doubleClick(preview().querySelector('pre')!);
    expect(box().value).toBe('```sh\n# code\n```');
  });

  it('leaving it with nothing typed writes nothing', async () => {
    await open();
    doubleClick('wrod');
    leave();
    await settle();
    noBox();
    expect(puts).toHaveLength(0);
    expect(screen.queryByTestId('block-edit-changed')).toBeNull();
  });

  it('the front matter does not open; it says where to edit it', async () => {
    await open();
    fireEvent.doubleClick([...preview().querySelectorAll('h2')].find((h) => h.textContent!.includes('title: x'))!);
    noBox();
    expect(screen.getByTestId('block-edit-why').textContent).toContain('Choose Edit');
  });

  it('a double click on a button in the document is that button\'s', async () => {
    await open();
    fireEvent.doubleClick(preview().querySelector('button')!); // the fence's Copy
    noBox();
  });

  it('Cmd+Enter and Cmd+S save and give the focus back to the block; Escape gives up and closes only the box', async () => {
    await open();
    doubleClick('wrod');
    type(P1_FIXED);
    fireEvent.keyDown(box(), { key: 'Enter', metaKey: true });
    await waitFor(() => expect(disk).toContain(P1_FIXED));
    expect(document.activeElement).toBe(block(P1_FIXED));
    fireEvent.keyDown(document.activeElement!, { key: 'Enter' });
    type('more');
    fireEvent.keyDown(box(), { key: 's', ctrlKey: true });
    await waitFor(() => expect(disk).toBe(DOC.replace(P1, 'more')));
    fireEvent.keyDown(document.activeElement!, { key: 'Enter' });
    type('never');
    fireEvent.keyDown(box(), { key: 'Escape' });
    await settle();
    noBox();
    expect(props.onClose).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(block('more'));
    expect(disk).toBe(DOC.replace(P1, 'more'));
  });

  it('a key that ends an input-method composition neither saves nor closes', async () => {
    await open();
    doubleClick('wrod');
    fireEvent.keyDown(box(), { key: 'Escape', keyCode: 229 });
    expect(box()).toBeTruthy();
    fireEvent.keyDown(box(), { key: 'Enter', metaKey: true, isComposing: true });
    expect(box()).toBeTruthy();
  });

  it('going to another window is not leaving the box', async () => {
    await open();
    doubleClick('wrod');
    type('half');
    const el = box();
    // the window loses the focus, the element keeps it
    el.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));
    expect(box().value).toBe('half');
    expect(puts).toHaveLength(0);
  });

  it('choosing Edit with a box open is leaving it: saved, not lost', async () => {
    await open();
    doubleClick('wrod');
    type(P1_FIXED);
    fireEvent.click(screen.getByTestId('editor-view-source')); // no blur: a key press on the button
    await waitFor(() => expect(disk).toBe(DOC.replace(P1, P1_FIXED)));
    expect((screen.getByTestId('file-editor-textarea') as HTMLTextAreaElement).value).toBe(DOC.replace(P1, P1_FIXED));
  });

  it('the panel being taken away with a box open saves it too', async () => {
    const { unmount } = await open();
    doubleClick('wrod');
    type(P1_FIXED);
    unmount();
    await waitFor(() => expect(disk).toBe(DOC.replace(P1, P1_FIXED)));
  });

  it('switching chats by a key while a box is open saves it, to its own file', async () => {
    const { again } = await open({ tabScopeKey: 'chat-1' });
    doubleClick('wrod');
    type(P1_FIXED);
    // the other chat's Canvas shows another file: the panel stays, its file goes
    again({ tabScopeKey: 'chat-2', initialFile: { filePath: '/ws/b.md', fileName: 'b.md' } });
    await waitFor(() => expect(puts).toEqual([DOC.replace(P1, P1_FIXED)]));
    expect(putPaths).toEqual(['/ws/a.md']);
  });

  it('the same file back before that save is through: the next edit does not undo it', async () => {
    const { again } = await open({ tabScopeKey: 'chat-1' });
    doubleClick('wrod');
    type(P1_FIXED);
    let through = () => {};
    hold = new Promise((r) => { through = r; });
    again({ tabScopeKey: 'chat-2', initialFile: undefined });
    await settle();
    again({ tabScopeKey: 'chat-1' });
    await waitFor(() => expect(block('First')).toBeTruthy());
    await act(async () => { through(); await new Promise((r) => setTimeout(r, 0)); });
    hold = null;
    expect(disk).toBe(DOC.replace(P1, P1_FIXED));
    doubleClick('two');
    type('- one\n- 2');
    leave();
    // over the first edit it would be a newer version overwritten: it asks instead
    await waitFor(() => expect(screen.queryByTestId('unsaved-warning-overwrite') ?? (disk.includes('- 2') || null)).toBeTruthy());
    expect(disk).toContain(P1_FIXED);
  });

  it('a second box typed in while the first is being saved still counts as unsaved', async () => {
    await open();
    doubleClick('wrod');
    type(P1_FIXED);
    let through = () => {};
    hold = new Promise((r) => { through = r; });
    leave();
    doubleClick('two');
    type('- one\n- 2');
    await act(async () => { through(); await new Promise((r) => setTimeout(r, 0)); });
    expect(props.onDirtyChange).toHaveBeenLastCalledWith(true);
  });

  it('a file deleted while a box is open is not written again without a question', async () => {
    const addToast = vi.fn();
    const toasts = { addToast, removeToast: vi.fn(), toasts: [] } as unknown as React.ContextType<typeof ToastContext>;
    render(<ToastContext.Provider value={toasts}><FileViewer initialFile={file} {...props} /></ToastContext.Provider>);
    await screen.findByTestId('markdown-preview-box');
    doubleClick('wrod');
    type(P1_FIXED);
    gone = true;
    act(() => { window.dispatchEvent(new CustomEvent('swarm:file-changed', { detail: { path: '/ws/a.md', operation: 'deleted' } })); });
    await waitFor(() => expect(addToast).toHaveBeenCalledWith(expect.objectContaining({ severity: 'error' })));
    expect(puts).toHaveLength(0);
  });

  it('a reload that makes the file too large to draw leaves the open box, and its text, alone', async () => {
    await open();
    doubleClick('wrod');
    type(P1_FIXED);
    const big = `${DOC}\n${'x'.repeat(HIGHLIGHT_MAX_CHARS)}`;
    await rewrite(big);
    expect(box().value).toBe(P1_FIXED);
    leave();
    await waitFor(() => expect(disk).toBe(big.replace(P1, P1_FIXED)));
  });

  it('says how to leave the box while it is open', async () => {
    await open();
    expect(screen.queryByTestId('block-edit-hint')).toBeNull();
    doubleClick('wrod');
    expect(document.getElementById(box().getAttribute('aria-describedby')!)).toBe(screen.getByTestId('block-edit-hint'));
  });

  it('counts as unsaved while it is typed in, and not after the save', async () => {
    await open();
    doubleClick('wrod');
    expect(props.onDirtyChange).not.toHaveBeenCalledWith(true);
    type(P1_FIXED);
    expect(props.onDirtyChange).toHaveBeenLastCalledWith(true);
    leave();
    await waitFor(() => expect(props.onDirtyChange).toHaveBeenLastCalledWith(false));
  });
});

describe('the keyboard', () => {
  it('one block is the Tab stop, arrows go from block to block, Enter opens', async () => {
    await open();
    const stops = () => [...preview().querySelectorAll<HTMLElement>('.md-block')].filter((b) => b.tabIndex === 0);
    expect(stops()).toEqual([block('Title')]);
    act(() => stops()[0].focus());
    fireEvent.keyDown(document.activeElement!, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(block('First'));
    expect(stops()).toEqual([block('First')]);
    fireEvent.keyDown(document.activeElement!, { key: 'Enter' });
    expect(box().value).toBe(P1);
    expect(box().getAttribute('aria-label')).toBeTruthy();
  });

  it('after a click the arrows are left to scrolling', async () => {
    await open();
    fireEvent.mouseDown(block('First'));
    act(() => block('First').focus());
    expect(fireEvent.keyDown(block('First'), { key: 'ArrowDown' })).toBe(true); // not taken
    expect(document.activeElement).toBe(block('First'));
    // later back by the keyboard: the arrows go from block to block again
    fireEvent.mouseUp(document.body); // let go outside the preview
    act(() => { block('First').blur(); block('First').focus(); });
    fireEvent.keyDown(block('First'), { key: 'ArrowDown' });
    expect(document.activeElement).toBe(block('two'));
  });
});

describe('the file was reloaded while the box was open', () => {
  it('the block moved: the edit goes to its new place, the rest is the new version', async () => {
    await open();
    doubleClick('wrod');
    await rewrite(DOC.replace('# Title', '# Title\n\nadded above').replace('- two', '- 2'));
    expect(box().value).toBe(P1);
    expect(preview().textContent).not.toContain('added above');   // the page round the box stands still
    type(P1_FIXED);
    leave();
    await waitFor(() => expect(disk).toBe(DOC.replace('# Title', '# Title\n\nadded above').replace('- two', '- 2').replace(P1, P1_FIXED)));
    expect(preview().textContent).toContain('added above');
  });

  const changed = DOC.replace(P1, 'Swarm rewrote this.');
  async function conflict() {
    await open();
    doubleClick('wrod');
    type(P1_FIXED);
    await rewrite(changed);
    leave();
    await question();
    expect(disk).toBe(changed);
    expect(puts).toHaveLength(0);
  }
  it('the block changed: the conflict question, nothing written, and going on keeps the typed text', async () => {
    await conflict();
    fireEvent.click(screen.getByTestId('unsaved-warning-continue'));
    expect(box().value).toBe(P1_FIXED);
    expect(document.activeElement).toBe(box());
    // and no later save slips past the check with it
    fireEvent.keyDown(box(), { key: 'Enter', ctrlKey: true });
    await question();
    expect(disk).toBe(changed);
    // given up, nothing of it is left in the editor to be saved over the newer version
    fireEvent.click(screen.getByTestId('unsaved-warning-continue'));
    fireEvent.keyDown(box(), { key: 'Escape' });
    expect(block('Swarm rewrote this.')).toBeTruthy();
    expect(screen.queryByTestId('file-editor-save')).toBeNull();
  });
  it('"save mine" writes what the person saw, with their edit', async () => {
    await conflict();
    fireEvent.click(screen.getByTestId('unsaved-warning-overwrite'));
    await waitFor(() => expect(disk).toBe(DOC.replace(P1, P1_FIXED)));
    noBox();
  });
  it('"save mine" covers the version it was asked about, not one that came while it asked', async () => {
    await conflict();
    await rewrite('and once more');
    fireEvent.click(screen.getByTestId('unsaved-warning-overwrite'));
    await settle();
    await question();
    expect(disk).toBe('and once more');
  });
  it('the panel is gone before it can ask: the person is told it was not saved', async () => {
    const addToast = vi.fn();
    const toasts = { addToast, removeToast: vi.fn(), toasts: [] } as unknown as React.ContextType<typeof ToastContext>;
    const { unmount } = render(<ToastContext.Provider value={toasts}><FileViewer initialFile={file} {...props} /></ToastContext.Provider>);
    await screen.findByTestId('markdown-preview-box');
    doubleClick('wrod');
    type(P1_FIXED);
    await rewrite(changed);
    unmount();
    await settle();
    expect(addToast).toHaveBeenCalledWith(expect.objectContaining({ severity: 'error', message: expect.stringContaining('a.md') }));
    expect(disk).toBe(changed);
  });
  it('the panel goes while it asks: the person is told it was not saved, and only then', async () => {
    const addToast = vi.fn();
    const toasts = { addToast, removeToast: vi.fn(), toasts: [] } as unknown as React.ContextType<typeof ToastContext>;
    const view = render(<ToastContext.Provider value={toasts}><FileViewer initialFile={file} {...props} /></ToastContext.Provider>);
    await screen.findByTestId('markdown-preview-box');
    doubleClick('wrod');
    type(P1_FIXED);
    await rewrite(changed);
    leave();
    await question();
    expect(addToast).not.toHaveBeenCalled();
    view.unmount();
    expect(addToast).toHaveBeenCalledTimes(1);
  });
  it('the disk version drops the edit', async () => {
    await conflict();
    fireEvent.click(screen.getByTestId('unsaved-warning-discard'));
    await waitFor(() => expect(block('Swarm rewrote this.')).toBeTruthy());
    noBox();
    expect(disk).toBe(changed);
  });
});

describe('a refused save', () => {
  it('a newer version nobody told the app about is not overwritten, and the typed text stays', async () => {
    await open();
    doubleClick('wrod');
    type(P1_FIXED);
    disk = 'newer';
    leave();
    await question();
    expect(disk).toBe('newer');
    fireEvent.click(screen.getByTestId('unsaved-warning-continue'));
    expect(block(P1_FIXED)).toBeTruthy();
    expect(screen.getByTestId('file-editor-save')).toBeTruthy(); // still unsaved, and says so
    expect(screen.queryByTestId('block-edit-changed')).toBeNull();
  });
  it('taking the disk version leaves no "Changed", and nothing to undo', async () => {
    await open();
    doubleClick('wrod');
    type(P1_FIXED);
    disk = 'newer';
    leave();
    await question();
    fireEvent.click(screen.getByTestId('unsaved-warning-discard'));
    await waitFor(() => expect(block('newer')).toBeTruthy());
    await settle();
    expect(screen.queryByTestId('block-edit-changed')).toBeNull();
    fireEvent.keyDown(block('newer'), { key: 'z', metaKey: true });
    await settle();
    expect(disk).toBe('newer');
  });
  it('the same when the save fails for another reason', async () => {
    await open();
    refuse = new Error('disk full');
    doubleClick('wrod');
    type(P1_FIXED);
    leave();
    await settle();
    expect(disk).toBe(DOC);
    expect(block(P1_FIXED)).toBeTruthy();
    expect(screen.queryByTestId('block-edit-changed')).toBeNull();
  });
});

describe('Undo', () => {
  it('is offered once the save is through, however long the question before it took', async () => {
    await open();
    doubleClick('wrod');
    type(P1_FIXED);
    disk = 'newer';
    vi.useFakeTimers({ shouldAdvanceTime: true });
    leave();
    await question();
    act(() => { vi.advanceTimersByTime(20_000); });
    expect(screen.queryByTestId('block-edit-changed')).toBeNull();
    fireEvent.click(screen.getByTestId('unsaved-warning-overwrite'));
    expect(await screen.findByTestId('block-edit-changed')).toBeTruthy();
  });
  async function edited(source = P1_FIXED) {
    await open();
    doubleClick('wrod');
    type(source);
    fireEvent.keyDown(box(), { key: 'Enter', metaKey: true });
    await screen.findByTestId('block-edit-changed');
  }
  it('puts the old source back and saves it', async () => {
    await edited('Now\n\nthree\n\nblocks');
    fireEvent.click(screen.getByTestId('block-edit-undo'));
    await waitFor(() => expect(disk).toBe(DOC));
    expect(block(P1)).toBeTruthy();
    expect(screen.queryByTestId('block-edit-changed')).toBeNull();
  });
  it('Cmd+Z right after the save does the same', async () => {
    await edited();
    fireEvent.keyDown(document.activeElement!, { key: 'z', metaKey: true });
    await waitFor(() => expect(disk).toBe(DOC));
  });
  it('Cmd+Z does nothing once something else changed the text', async () => {
    await edited();
    await rewrite(`${disk}\nmore`);
    fireEvent.keyDown(block('First'), { key: 'z', metaKey: true });
    await settle();
    expect(disk).toContain(P1_FIXED);
  });
  it('after a reload it goes to the block\'s new place', async () => {
    await edited();
    await rewrite(disk.replace('# Title', '# Title\n\nadded'));
    fireEvent.click(screen.getByTestId('block-edit-undo'));
    await waitFor(() => expect(disk).toBe(DOC.replace('# Title', '# Title\n\nadded')));
  });
  it('asks when the block was changed since', async () => {
    await edited();
    const now = disk.replace(P1_FIXED, 'Swarm again');
    await rewrite(now);
    fireEvent.click(screen.getByTestId('block-edit-undo'));
    await question();
    expect(disk).toBe(now);
  });
  it('the bar goes when a turn starts and does not come back after it', async () => {
    const { again } = await open();
    doubleClick('wrod');
    type(P1_FIXED);
    leave();
    await screen.findByTestId('block-edit-changed');
    again({ turnRunning: true });
    expect(screen.queryByTestId('block-edit-changed')).toBeNull();
    again({ turnRunning: false });
    expect(screen.queryByTestId('block-edit-changed')).toBeNull();
  });
  it('the bar leaves by itself, but not from under the pointer', async () => {
    await edited();
    vi.useFakeTimers();
    fireEvent.mouseEnter(screen.getByTestId('block-edit-changed'));
    act(() => { vi.advanceTimersByTime(9000); });
    expect(screen.getByTestId('block-edit-changed')).toBeTruthy();
    fireEvent.mouseLeave(screen.getByTestId('block-edit-changed'));
    act(() => { vi.advanceTimersByTime(9000); });
    expect(screen.queryByTestId('block-edit-changed')).toBeNull();
  });
});

describe('when nothing may be changed', () => {
  const tools = () => ['selection-edit-btn', 'selection-delete-btn'].filter((id) => screen.queryByTestId(id));
  it('a read-only file says so; the toolbar has no Edit or Delete', async () => {
    readonly = true;
    await open();
    doubleClick('wrod');
    noBox();
    expect(screen.getByTestId('block-edit-why').textContent).toBe('This file is read-only.');
    expect(screen.getByTestId('selection-toolbar')).toBeTruthy();
    expect(tools()).toEqual([]);
    expect(preview().querySelector('[tabindex="0"]')).toBeNull();
  });
  it('while this chat runs a turn, and again once it is done', async () => {
    const { again } = await open({ turnRunning: true });
    doubleClick('wrod');
    noBox();
    expect(screen.getByTestId('block-edit-why').textContent).toContain('Swarm is working');
    expect(tools()).toEqual([]);
    fireEvent.keyDown(block('First'), { key: 'Enter' });
    noBox();
    again({ turnRunning: false });
    doubleClick('wrod');
    expect(box().value).toBe(P1);
  });
  it('a turn that starts while a box is open does not cost what was typed', async () => {
    const { again } = await open();
    doubleClick('wrod');
    type(P1_FIXED);
    again({ turnRunning: true });
    leave();
    await waitFor(() => expect(disk).toBe(DOC.replace(P1, P1_FIXED)));
    // it says that it saved, without an Undo that would write while Swarm works
    expect(await screen.findByTestId('block-edit-changed')).toBeTruthy();
    expect(screen.queryByTestId('block-edit-undo')).toBeNull();
  });
  it('a file too large for the preview says so', async () => {
    disk = 'x'.repeat(HIGHLIGHT_MAX_CHARS + 1);
    render(<FileViewer initialFile={file} {...props} />);
    fireEvent.click(await screen.findByTestId('editor-view-preview'));
    fireEvent.doubleClick(await screen.findByTestId('large-preview-fallback'));
    expect(screen.getByTestId('block-edit-why').textContent).toContain('too large');
  });
});

describe('the selection toolbar', () => {
  it('stays after a double click; Comment closes the untouched box and comments on the word', async () => {
    await open();
    doubleClick('wrod');
    expect(screen.getByTestId('selection-toolbar')).toBeTruthy();
    fireEvent.click(screen.getByTestId('selection-comment-btn'));
    noBox();
    expect(screen.getByTestId('comment-box-quote').textContent).toBe('wrod');
    expect(puts).toHaveLength(0);
  });
  it('goes when the selection in the box moves on: it is about the word it was opened on', async () => {
    await open();
    doubleClick('wrod');
    fireEvent.select(box());
    expect(screen.getByTestId('selection-toolbar')).toBeTruthy(); // nothing moved
    box().setSelectionRange(2, 2);
    fireEvent.select(box());
    expect(screen.queryByTestId('selection-toolbar')).toBeNull();
  });
  it('goes when the mouse selects something else in the box, once the button is let go', async () => {
    await open();
    doubleClick('wrod');
    fireEvent.mouseDown(box());
    box().setSelectionRange(0, 5);
    fireEvent.select(box());
    expect(screen.getByTestId('selection-toolbar')).toBeTruthy(); // still dragging
    fireEvent.mouseUp(box());
    expect(screen.queryByTestId('selection-toolbar')).toBeNull();
  });
  it('what was selected in the preview is not offered for Edit or Delete in the Edit view', async () => {
    await open();
    select(' with a wrod');
    expect(screen.getByTestId('selection-delete-btn')).toBeTruthy();
    fireEvent.click(screen.getByTestId('editor-view-source'));
    const text = screen.getByTestId('file-editor-textarea') as HTMLTextAreaElement;
    text.setSelectionRange(0, 3);
    fireEvent.select(text);
    expect(screen.getByTestId('selection-toolbar')).toBeTruthy();
    expect(screen.queryByTestId('selection-edit-btn')).toBeNull();
    expect(screen.queryByTestId('selection-delete-btn')).toBeNull();
    // nor after coming back with nothing selected
    window.getSelection()!.removeAllRanges();
    fireEvent.click(screen.getByTestId('editor-view-preview'));
    expect(screen.queryByTestId('selection-delete-btn')).toBeNull();
  });
  it('goes with the first key typed', async () => {
    await open();
    doubleClick('wrod');
    type('x');
    expect(screen.queryByTestId('selection-toolbar')).toBeNull();
  });
  it('Edit opens the block the selection is in, on the selected text', async () => {
    await open();
    select('paragraph', block('Second'));
    fireEvent.click(screen.getByTestId('selection-edit-btn'));
    expect(box().value).toBe('Second **paragraph** here.');
    expect([box().selectionStart, box().selectionEnd]).toEqual([9, 18]);
  });
  it('Delete takes away exactly the selected text, and can be undone', async () => {
    await open();
    select(' with a wrod');
    fireEvent.click(screen.getByTestId('selection-delete-btn'));
    await waitFor(() => expect(disk).toBe(DOC.replace(' with a wrod', '')));
    fireEvent.click(await screen.findByTestId('block-edit-undo'));
    await waitFor(() => expect(disk).toBe(DOC));
  });
  it('Delete is not offered where the source says it in another way, Edit is', async () => {
    await open();
    select('paragraph', block('Second'));   // all of a bold word: `****` would be left
    expect(screen.getByTestId('selection-edit-btn')).toBeTruthy();
    expect(screen.queryByTestId('selection-delete-btn')).toBeNull();
  });
  it('a selection over two blocks can only be commented on', async () => {
    await open();
    const r = document.createRange();
    r.setStart(block('First').querySelector('p')!.firstChild!, 2);
    r.setEnd(block('Second').querySelector('p')!.firstChild!, 3);
    r.getBoundingClientRect = () => ({ top: 1, bottom: 2, left: 1, right: 2, width: 1, height: 1, x: 1, y: 1, toJSON: () => ({}) });
    window.getSelection()!.removeAllRanges(); window.getSelection()!.addRange(r);
    fireEvent.mouseUp(preview());
    expect(screen.getByTestId('selection-comment-btn')).toBeTruthy();
    expect(screen.queryByTestId('selection-edit-btn')).toBeNull();
    expect(screen.queryByTestId('selection-delete-btn')).toBeNull();
  });
});

it('CRLF: the disk holds the file\'s own line ends (the backend\'s part), the editor sends LF', async () => {
  // GET /workspace/file serves LF; what goes back must be LF too, or line ends would double
  await open();
  doubleClick('two');
  type('- one\n- two\n- three');
  leave();
  await waitFor(() => expect(puts[0]).toBe(DOC.replace('- two', '- two\n- three')));
  expect(puts[0]).not.toContain('\r');
});
