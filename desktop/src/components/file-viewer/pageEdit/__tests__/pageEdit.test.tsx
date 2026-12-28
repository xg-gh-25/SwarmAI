/**
 * Words of an HTML page changed where they stand (docs/design/2026-12-27-canvas-review-in-place.md §5).
 *
 * Methodology: the REAL FileViewer, HtmlRenderer and box over a small disk that checks
 * revisions like the backend. The page is played by the test: its messages are dispatched with
 * the frame's window as their source, after the focus went there as a real double click brings
 * it. What the page's own script says is checked in pageText.test.ts and in real browsers (the
 * walk canvas-edit-page-words); the bytes of a save in backend/tests/test_workspace_save_revision.py.
 *
 * Questions: is only the pointed-at text saved, over the version that was read; does a page's
 * message ever write, save, close or fill a box with its own words; is a newer file kept; is
 * nothing opened while a turn runs, for a read-only file, on an older version, without a chat;
 * do typed words survive a refused save; does Undo put the very text back?
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, waitFor, fireEvent, act } from '@testing-library/react';
import FileViewer from '../../FileViewer';
import { CanvasChat } from '../../canvasChat';
import { CanvasShown } from '../../CanvasBeside';
import { PageEditBox } from '../PageEditBox';
import { ToastContext } from '../../../../contexts/ToastContext';
import { setRemote } from '../../../../services/remoteSession';
import { addCanvasComment, resetCanvasComments } from '../../../../services/canvasComments';

let disk = '';
let readonly = false;
let encoding = 'utf-8';
let gone = false;
let refuse: Error | null = null;
let hold: Promise<void> | null = null;      // a save waits for it
let holdMeta: Promise<void> | null = null;
const puts: { content: string; session?: string; exact?: boolean }[] = [];
let reads = 0;
const exactReads: boolean[] = [];
const rev = (s: string) => `rev(${s})`;
const version = (n: number, id: string) => ({ id, n, by: 'swarm', why: { kind: 'created' }, at: '2026-12-27T00:00:00Z', size: 1, revision: 'x', current: false });
vi.mock('../../../../services/tauri', () => ({ getApiBaseUrl: () => 'http://localhost:18321' }));
vi.mock('../../../../services/api', () => ({
  default: {
    get: vi.fn(async (url: string, config?: { params?: { exact?: number } }) => {
      if (url === '/workspace/file') {
        reads++;
        exactReads.push(config?.params?.exact === 1);
        if (gone) throw Object.assign(new Error('not found'), { statusCode: 404 });
        return { data: { content: disk, revision: rev(disk), encoding, readonly } };
      }
      if (url === '/workspace/file/meta' && holdMeta) await holdMeta;
      if (url === '/workspace/file/meta') return { data: { size: disk.length, mime_type: 'text/html' } };
      if (url.endsWith('/versions')) return { data: { versions: [version(2, 'v2'), version(1, 'v1')], revision: rev(disk), restorable: true } };
      if (url.endsWith('/comments')) return { data: { comments: [], root: '/ws' } };
      return { data: {} };
    }),
    put: vi.fn(async (_url: string, body: { content: string; expected_revision?: string; exact?: boolean }, config: { params: { session_id?: string } }) => {
      if (hold) await hold;
      if (refuse) throw refuse;
      if (body.expected_revision !== (gone ? '' : rev(disk))) throw Object.assign(new Error('changed_on_disk'), { statusCode: 409, detail: 'changed_on_disk' });
      disk = body.content;
      gone = false;
      puts.push({ content: body.content, session: config.params.session_id, exact: body.exact });
      return { data: { revision: rev(disk) } };
    }),
    post: vi.fn(async () => ({ data: {} })),
    delete: vi.fn(async () => ({ data: {} })),
  },
}));

const DOC = '<!doctype html>\n<body><h1>Report</h1>\n<p>Revenue grew by <b>twelve</b> percent &amp; more.</p>\n<div id="out"></div><script>out.innerHTML = "<p>Drawn</p>"</script></body>\n';
const toasts: string[] = [];
const toast = { addToast: (x: { message: string }) => { toasts.push(x.message); }, removeToast: () => {} } as unknown as React.ContextType<typeof ToastContext>;
const file = { filePath: '/ws/a.html', fileName: 'a.html' };
type Extra = Partial<React.ComponentProps<typeof FileViewer>> & { chat?: string | null | false };
const ui = ({ chat = 's1', ...extra }: Extra = {}) => {
  const viewer = <FileViewer initialFile={file} onClose={() => {}} variant="panel" {...extra} />;
  return <ToastContext.Provider value={toast}>{chat === false ? viewer : <CanvasChat.Provider value={{ sessionId: chat, tabId: 't1' }}>{viewer}</CanvasChat.Provider>}</ToastContext.Provider>;
};

const frame = () => screen.getByTestId('html-preview-iframe') as HTMLIFrameElement;
const nonce = () => /&canvas=([0-9a-f]+)/.exec(frame().src)![1];
const rect = [0.1, 0.1, 0.2, 0.05];
const NODE = { path: 'body > p:nth-of-type(1)', nth: 0, text: 'Revenue grew by ', alone: true, before: '', after: '', lines: false, select: [8, 12] };
const said = (m = {}, node: object | null = NODE) => ({ text: 'Revenue grew by twelve percent & more.', path: 'body > p:nth-of-type(1)', rect, node, word: 'grew', ...m });
const drawnNode = { ...NODE, path: 'body > div:nth-of-type(1) > p:nth-of-type(1)', text: 'Drawn', select: [0, 5] };
const drawn = () => said({ text: 'Drawn', path: drawnNode.path }, drawnNode);
/** Real time: a frame for the message, and what it starts. */
const settle = (ms = 40) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });
async function page(t: string, m: object = {}, keys = true) {
  await act(async () => {
    if (keys) frame().focus();
    window.dispatchEvent(new MessageEvent('message', { data: { swarmCanvas: 1, n: nonce(), t, ...m }, source: frame().contentWindow }));
  });
  await settle();
}
const greets = () => page('hello', { x: 0, y: 0, hash: '', inner: [] }, false);
async function open(extra?: Extra) {
  const view = render(ui(extra));
  await screen.findByTestId('html-preview-iframe');
  await greets();
  return { ...view, again: (more: Extra) => view.rerender(ui({ ...extra, ...more })) };
}
const box = () => screen.getByTestId<HTMLTextAreaElement>('page-edit-input');
const noBox = () => expect(screen.queryByTestId('page-edit-input')).toBeNull();
const type = (value: string) => fireEvent.change(box(), { target: { value } });
const press = (key: string, more = {}) => fireEvent.keyDown(box(), { key, ...more });
/** A double click on the first words, and the moment in which the box takes no key. */
async function edit(m: object = said()) {
  await page('edit', m);
  await screen.findByTestId('page-edit-input');
  await settle(420);
}
const FIXED = DOC.replace('grew', 'fell');

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
  localStorage.clear();
  resetCanvasComments();
  disk = DOC; readonly = false; encoding = 'utf-8'; gone = false; refuse = null; hold = null; holdMeta = null; puts.length = 0; reads = 0; exactReads.length = 0; toasts.length = 0;
});
afterEach(() => { setRemote(null); vi.unstubAllGlobals(); });

describe('changing words of the page', () => {
  it('a double click: the file\'s own words in the box, the word selected; Enter saves only them, as the person\'s', async () => {
    await open();
    expect(reads).toBe(0);                                  // nothing is read before an edit begins
    await edit();
    expect(box().value).toBe('Revenue grew by');          // the part before the bold, not all of the block
    expect(box().value.slice(box().selectionStart, box().selectionEnd)).toBe('grew');
    expect(box()).toHaveFocus();
    expect(screen.getByTestId('page-edit-cover')).toBeInTheDocument();
    const before = frame().src;
    type('Revenue fell by');
    press('Enter');
    await waitFor(() => expect(disk).toBe(FIXED));
    await waitFor(noBox);
    expect(puts).toEqual([{ content: FIXED, session: 's1', exact: true }]);
    expect(exactReads).toEqual([true]);                    // with the file's own line ends, both ways
    expect(await screen.findByTestId('block-edit-changed')).toHaveTextContent('Changed');
    await waitFor(() => expect(frame().src).not.toBe(before)); // loaded again
    expect(frame()).toHaveFocus();
  });

  it('Undo puts the very text back', async () => {
    await open();
    await edit();
    type('<b>x</b>');
    press('Enter');
    await waitFor(() => expect(disk).toBe(DOC.replace('Revenue grew by', '&lt;b&gt;x&lt;/b&gt;')));
    fireEvent.click(await screen.findByTestId('block-edit-undo'));
    await waitFor(() => expect(disk).toBe(DOC));
    await waitFor(() => expect(screen.queryByTestId('block-edit-changed')).toBeNull());
  });

  it('Undo is in the bar when the line that says Changed is gone, until a turn starts', async () => {
    const { again } = await open();
    await edit();
    type('Revenue fell by');
    press('Enter');
    await waitFor(() => expect(disk).toBe(FIXED));
    await screen.findByTestId('html-undo');
    await greets();
    await edit(said({}, { ...NODE, text: 'Revenue fell by ' }));
    expect(screen.queryByTestId('html-undo')).toBeNull();
    press('Escape');                                        // another box, given up: the last change can still be undone
    expect(screen.queryByTestId('block-edit-changed')).toBeNull();
    again({ turnRunning: true });
    expect(screen.queryByTestId('html-undo')).toBeNull();
    again({ turnRunning: false });
    fireEvent.click(screen.getByTestId('html-undo'));
    await waitFor(() => expect(disk).toBe(DOC));
    await waitFor(() => expect(screen.queryByTestId('html-undo')).toBeNull());
  });

  it('the page loads again after an Undo that overlaps the reload before it', async () => {
    await open();
    await edit();
    let metaDone = () => {};
    holdMeta = new Promise((r) => { metaDone = r; });
    type('Revenue fell by');
    press('Enter');
    const undo = await screen.findByTestId('block-edit-undo');
    let putDone = () => {};
    hold = new Promise((r) => { putDone = r; });
    fireEvent.click(undo);
    await act(async () => { metaDone(); holdMeta = null; });
    await settle();                                         // the entry of the file is another one now
    const before = frame().src;
    await act(async () => { putDone(); });
    await waitFor(() => expect(disk).toBe(DOC));
    await waitFor(() => expect(frame().src).not.toBe(before));
  });

  it('Enter held down from the button that opened the box does not close it', async () => {
    await open();
    await edit();
    press('Enter', { repeat: true });
    await settle();
    expect(box()).toBeInTheDocument();
    press('Enter');
    await waitFor(noBox);
  });

  it('leaving the box saves; Escape gives up; nothing typed writes nothing', async () => {
    await open();
    await edit();
    type('never');
    press('Escape');
    noBox();
    expect(frame()).toHaveFocus();
    await edit();
    fireEvent.mouseDown(screen.getByTestId('page-edit-cover'));
    await waitFor(noBox);
    expect(puts).toHaveLength(0);
    await edit();
    type('Revenue fell by');
    fireEvent.mouseDown(screen.getByTestId('page-edit-cover'));
    await waitFor(() => expect(disk).toBe(FIXED));
  });

  it('a key that ends an input-method composition does not save', async () => {
    await open();
    await edit();
    type('half');
    press('Enter', { isComposing: true });
    press('Enter', { keyCode: 229 });
    await settle();
    expect(box().value).toBe('half');
    expect(puts).toHaveLength(0);
  });

  it('the file taken away with a box open: saved, not lost', async () => {
    const { unmount } = await open();
    await edit();
    type('Revenue fell by');
    unmount();
    await waitFor(() => expect(disk).toBe(FIXED));
  });

  it('a page of the app over the Canvas: the box is left, so saved', async () => {
    const over = (shown: boolean) => <CanvasShown.Provider value={shown}>{ui()}</CanvasShown.Provider>;
    const { rerender } = render(over(true));
    await screen.findByTestId('html-preview-iframe');
    await greets();
    await edit();
    type('Revenue fell by');
    rerender(over(false));
    await waitFor(() => expect(disk).toBe(FIXED));
    await waitFor(noBox);
  });

  it('Edit in the selection\'s bar and in the file\'s bar ask the page what is chosen', async () => {
    await open();
    const asks: unknown[] = [];
    vi.spyOn(frame().contentWindow!, 'postMessage').mockImplementation(((m: { t: string }) => { if (m.t === 'edit') asks.push(m); }) as never);
    await page('select', { text: 'grew by twelve', path: 'body > p:nth-of-type(1)', rect });
    expect(screen.queryByTestId('selection-edit-btn')).toBeNull(); // it is in more than one text
    await page('select', { text: 'grew', path: 'body > p:nth-of-type(1)', rect, one: true });
    fireEvent.click(screen.getByTestId('selection-edit-btn'));
    expect(asks).toHaveLength(1);
    await edit();
    press('Escape');
    screen.getByTestId('html-edit').focus();
    fireEvent.click(screen.getByTestId('html-edit'));
    expect(asks).toHaveLength(2);
    await page('edit', said(), false);                      // the keys are on the button, and it was asked
    expect(box().value).toBe('Revenue grew by');
    press('Escape');
    screen.getByTestId('html-edit').focus();
    fireEvent.click(screen.getByTestId('html-edit'));
    await page('edit', { text: '' }, false);
    expect(screen.getByTestId('block-edit-why')).toHaveTextContent('Double-click the text to change');
    noBox();
  });
});

describe('text that cannot be changed here', () => {
  it('drawn by a script: the comment box, with why, and no edit box', async () => {
    await open();
    await page('edit', drawn());
    expect(await screen.findByTestId('comment-box-why')).toHaveTextContent('made by the page\'s own code');
    expect(screen.getByTestId('comment-box-quote')).toHaveTextContent('Drawn');
    noBox();
  });

  it('a place the page cannot name, and a file that is not UTF-8', async () => {
    await open();
    await page('edit', said({}, null));
    expect(await screen.findByTestId('comment-box-why')).toHaveTextContent('can\'t be edited here safely');
    fireEvent.keyDown(screen.getByTestId('html-comment-input'), { key: 'Escape' });
    encoding = 'base64'; readonly = true;
    await page('edit', said());
    expect(await screen.findByTestId('comment-box-why')).toHaveTextContent('can\'t be edited here safely');
  });

  it('the box can be given up for a comment on the word that was picked, or on the block', async () => {
    await open();
    await edit();
    press('Tab');                                           // goes to it: nothing is saved, nothing closes
    expect(box()).toBeInTheDocument();
    fireEvent.click(screen.getByTestId('page-edit-comment'));
    noBox();
    expect(screen.getByTestId('comment-box-quote').textContent).toBe('grew');
    expect(screen.queryByTestId('comment-box-why')).toBeNull();
    fireEvent.keyDown(screen.getByTestId('html-comment-input'), { key: 'Escape' });
    await edit(said({ word: '' }));
    fireEvent.click(screen.getByTestId('page-edit-comment'));
    expect(screen.getByTestId('comment-box-quote').textContent).toBe('Revenue grew by twelve percent & more.');
  });

  it('the comment box that says why, untouched, makes way for the next text; with words in it, it stays', async () => {
    await open();
    await page('edit', drawn());
    await screen.findByTestId('comment-box-why');
    expect(screen.getByTestId('html-comment-input')).toHaveAccessibleDescription(/own code/);
    await edit();
    expect(screen.queryByTestId('html-comment-box')).toBeNull();
    press('Escape');
    await page('edit', drawn());
    fireEvent.change(await screen.findByTestId('html-comment-input'), { target: { value: 'shorter' } });
    await page('edit', said());
    noBox();
    expect(screen.getByTestId<HTMLTextAreaElement>('html-comment-input').value).toBe('shorter');
  });
});

describe('not now, not here', () => {
  it('while the chat\'s turn runs: it says so, and nothing is read; a box that was open can still be saved', async () => {
    const { again } = await open({ turnRunning: true });
    await page('edit', said());
    noBox();
    expect(screen.getByTestId('block-edit-why')).toHaveTextContent('Swarm is working in this chat');
    expect(reads).toBe(0);
    // the word stays picked: it can be commented on, as ever
    expect(screen.getByTestId('selection-comment-btn')).toBeInTheDocument();
    expect(screen.queryByTestId('selection-edit-btn')).toBeNull();
    fireEvent.click(screen.getByTestId('selection-comment-btn'));
    expect(screen.getByTestId('comment-box-quote').textContent).toBe('grew');
    fireEvent.keyDown(screen.getByTestId('html-comment-input'), { key: 'Escape' });
    again({ turnRunning: false });
    await edit();
    again({ turnRunning: true });
    type('Revenue fell by');
    press('Enter');
    await waitFor(() => expect(disk).toBe(FIXED));
    await waitFor(noBox);
    expect(screen.queryByTestId('block-edit-undo')).toBeNull();
  });

  it('a read-only file, and a view that is only to look at', async () => {
    readonly = true;                                       // also what the backend says of a file outside the workspace
    const { unmount } = await open();
    await page('edit', said());
    noBox();
    expect(screen.getByTestId('block-edit-why')).toHaveTextContent('read-only');
    expect(screen.getByTestId('selection-comment-btn')).toBeInTheDocument();
    await page('edit', said());
    expect(reads).toBe(1);                                  // once is enough
    unmount();
    readonly = false;
    await open({ readOnly: true });
    await page('edit', said());
    noBox();
  });

  it.each([['no chat', false], ['a session on a Hive', 's-hive']] as const)('%s', async (_n, chat) => {
    setRemote('s-hive');
    await open({ chat });
    await page('edit', said());
    noBox();
    expect(screen.queryByTestId('comment-box-why')).toBeNull();
    expect(screen.queryByTestId('html-edit')).toBeNull();
    expect(reads).toBe(0);
  });

  it('a chat before its first message: the words are changed there too', async () => {
    await open({ chat: null });
    await edit();
    type('Revenue fell by');
    press('Enter');
    await waitFor(() => expect(puts).toEqual([{ content: FIXED, session: undefined, exact: true }]));
  });

  it('an older version on show: neither it nor the page under it can be edited', async () => {
    await open();
    fireEvent.click(await screen.findByTestId('versions'));
    fireEvent.click((await screen.findAllByTestId('version-row'))[1]);
    await screen.findByTestId('version-view');
    await waitFor(() => expect(screen.getAllByTestId('html-preview-iframe')).toHaveLength(2));
    const frames = screen.getAllByTestId<HTMLIFrameElement>('html-preview-iframe');
    for (const f of frames) {
      const n = /&canvas=([0-9a-f]+)/.exec(f.src)?.[1] ?? 'none';
      await act(async () => { f.focus(); window.dispatchEvent(new MessageEvent('message', { data: { swarmCanvas: 1, n, t: 'edit', ...said() }, source: f.contentWindow })); });
      await settle();
    }
    noBox();
    expect(reads).toBe(0);
  });
});

describe('the page is not trusted', () => {
  it('its messages write nothing, open no save, close no box, and put no word of theirs in it', async () => {
    await open();
    // a text of its own for a true place: that is no text of the file
    await page('edit', said({ text: 'forged' }, { ...NODE, text: 'forged' }));
    expect(screen.getByTestId('comment-box-why')).toBeInTheDocument();
    noBox();
    fireEvent.keyDown(screen.getByTestId('html-comment-input'), { key: 'Escape' });
    await edit(said({ text: 'forged' }));
    expect(box().value).toBe('Revenue grew by');
    type('Revenue fell by');
    for (const [t, m] of [['edit', drawn()], ['edit', said()], ['block', said()], ['select', said()], ['esc', {}], ['save', { text: 'x' }], ['mark', { id: 'x', rect }]] as const) {
      await page(t, m);                                     // it took the focus, too
      expect(box().value).toBe('Revenue fell by');
    }
    expect(puts).toHaveLength(0);
    expect(screen.queryByTestId('html-comment-box')).toBeNull();
    expect(reads).toBe(2);
  });

  it('a press on a comment\'s number, said by the page, does not open it over the box', async () => {
    await open();
    const c = addCanvasComment('s1', file.filePath, 'mine', { kind: 'block', quote: 'Revenue', element_path: 'body > p:nth-of-type(1)' });
    await edit();
    // a page that takes the focus over and over has it when its message is read
    const keys = vi.spyOn(document, 'activeElement', 'get').mockImplementation(() => frame());
    await page('mark', { id: c.id, rect }, false);
    keys.mockRestore();
    expect(screen.queryByTestId('html-comment-box')).toBeNull();
    expect(box()).toBeInTheDocument();
  });

  it('a box that is closed already does not take the focus back from the page', async () => {
    const still = { current: true };
    const none = () => {};
    const input = { current: null };
    render(<><iframe title="p" /><PageEditBox getTarget={() => ({ top: 0, bottom: 0, left: 0, width: 9 })} text="a" select={[0, 0]} lines={false} byPage={false} busy={false} away={false}
      inputRef={input} isOpen={() => still.current} onTyped={none} onLeave={none} onGiveUp={none} onComment={none} /></>);
    act(() => screen.getByTitle('p').focus());
    await settle();
    expect(box()).toHaveFocus();
    still.current = false;
    act(() => screen.getByTitle('p').focus());
    await settle();
    expect(screen.getByTitle('p')).toHaveFocus();
  });

  it('a page that takes the focus does not make the person leave the box', async () => {
    await open();
    await edit();
    type('Revenue f');
    act(() => frame().focus());
    await settle();
    expect(box()).toHaveFocus();
    expect(puts).toHaveLength(0);
  });

  it('it has no say while the keys are elsewhere, unless it was asked, and then once', async () => {
    await open();
    (document.activeElement as HTMLElement | null)?.blur();
    await page('edit', said(), false);
    noBox();
    expect(reads).toBe(0);
    fireEvent.click(screen.getByTestId('html-edit'));
    await page('edit', { text: '' }, false);
    await page('edit', said(), false);
    noBox();
  });

  it('what was being typed into the page is not taken for the file', async () => {
    await open();
    await page('edit', said());
    await screen.findByTestId('page-edit-input');
    expect(box().readOnly).toBe(true);
    press('Enter');
    await settle();
    expect(box()).toBeInTheDocument();
    for (let i = 0; i < 4; i++) { await settle(200); press('a'); }  // still typing, well past the first moment
    expect(box().readOnly).toBe(true);
    await settle(420);
    expect(box().readOnly).toBe(false);
  });

  it('nor when the page takes the focus over and over while they type, or an input method has the keys', async () => {
    await open();
    await page('edit', said());
    await screen.findByTestId('page-edit-input');
    for (let i = 0; i < 4; i++) { await settle(200); act(() => frame().focus()); await settle(5); }
    expect(box()).toHaveFocus();
    expect(box().readOnly).toBe(true);
    for (let i = 0; i < 4; i++) { await settle(200); press('Process', { keyCode: 229 }); }
    expect(box().readOnly).toBe(true);
    await settle(420);
    expect(box().readOnly).toBe(false);
  });
});

describe('a file that changed on disk is not overwritten', () => {
  const NEWER = DOC.replace('Report', 'Newer report');
  async function conflict() {
    await edit();
    disk = NEWER;
    type('Revenue fell by');
    press('Enter');
    await screen.findByTestId('unsaved-warning-overwrite');
    expect(disk).toBe(NEWER);
  }

  it('it asks; going on keeps what was typed, and it asks again', async () => {
    await open();
    await conflict();
    fireEvent.click(screen.getByTestId('unsaved-warning-continue'));
    await waitFor(() => expect(box()).toHaveFocus());
    expect(box().value).toBe('Revenue fell by');
    press('Enter');
    await screen.findByTestId('unsaved-warning-overwrite');
    expect(disk).toBe(NEWER);
  });

  it('the disk\'s version drops the edit; mine replaces it, with no way back from here', async () => {
    await open();
    await conflict();
    const before = frame().src;
    fireEvent.click(screen.getByTestId('unsaved-warning-discard'));
    noBox();
    expect(disk).toBe(NEWER);
    expect(frame().src).not.toBe(before);
    await greets();
    disk = DOC;
    await conflict();
    fireEvent.click(screen.getByTestId('unsaved-warning-overwrite'));
    await waitFor(() => expect(disk).toBe(FIXED));
    await waitFor(noBox);
    expect(screen.queryByTestId('block-edit-undo')).toBeNull();
  });

  it('an Undo over a newer file asks too', async () => {
    await open();
    await edit();
    type('Revenue fell by');
    press('Enter');
    const undo = await screen.findByTestId('block-edit-undo');
    disk = NEWER;
    fireEvent.click(undo);
    await screen.findByTestId('unsaved-warning-overwrite');
    expect(disk).toBe(NEWER);
  });

  it('a save that fails says so and keeps the words in the box', async () => {
    await open();
    await edit();
    refuse = new Error('no space left');
    type('Revenue fell by');
    press('Enter');
    await waitFor(() => expect(toasts.join()).toContain('no space left'));
    expect(box().value).toBe('Revenue fell by');
    refuse = null;
    press('Enter');
    await waitFor(() => expect(disk).toBe(FIXED));
  });
});
