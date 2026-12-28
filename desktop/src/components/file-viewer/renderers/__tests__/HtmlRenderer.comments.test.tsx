/**
 * HtmlRenderer — comments on an HTML page, and the page staying in place.
 *
 * Methodology: the real component, store and comment box in jsdom. The page itself is played
 * by the test: messages are dispatched with the frame's window as their source, and what the
 * app says to the page is recorded at that window's postMessage. The page's own script, and
 * where things are drawn, are checked in Chromium and WebKit (the Feature Map walk
 * canvas-comments-one-message).
 *
 * Questions: is a message from another window ignored; does a flood of forged ones give more
 * than one open box, a comment or a request; does an open box keep its words; do scroll and
 * hash go back after a rewrite; does a page that never answers get a whole-file comment; does
 * Escape close what is on top first; are there no comments without a chat; does a click on
 * another block never put the typed words on it; does the page get no say while the keys are
 * elsewhere?
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, act, cleanup } from '@testing-library/react';
import HtmlRenderer from '../HtmlRenderer';
import { ViewerBarHost } from '../../ViewerBar';
import { CanvasChat } from '../../canvasChat';
import { CanvasShown } from '../../CanvasBeside';
import api from '../../../../services/api';
import { addCanvasComment, loadCanvasComments, resetCanvasComments, sendCanvasComments } from '../../../../services/canvasComments';

vi.mock('../../../../services/api', () => ({ default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } }));
vi.mock('../../../../services/tauri', () => ({ getApiBaseUrl: () => 'http://localhost:18321' }));

const FILE = 'Reports/a.html';
let said: Record<string, unknown>[];
let onEscape: ReturnType<typeof vi.fn>;

function ui(reload = 0, sessionId: string | null = 's1', chat = true) {
  const view = <ViewerBarHost><HtmlRenderer filePath={FILE} fileName="a.html" encoding="utf-8" mimeType="text/html" reload={reload} onEscape={onEscape as () => boolean} /></ViewerBarHost>;
  return chat ? <CanvasChat.Provider value={{ sessionId, tabId: 't1' }}>{view}</CanvasChat.Provider> : view;
}
const frame = () => screen.getByTestId('html-preview-iframe') as HTMLIFrameElement;
const nonce = () => /&canvas=([0-9a-f]+)/.exec(frame().src)![1];
const place = (m = {}) => ({ x: 0, y: 0, hash: '', inner: [], ...m });
const ACTS = ['select', 'block', 'mark', 'esc'];
const rect = [0.1, 0.1, 0.2, 0.05];
const spot = (m = {}) => ({ text: 'Revenue grew', path: 'body > p', rect, ...m });

/** The page says something (and the frame that draws it passes). A real click or key in the
 *  page has brought the focus there. */
async function page(t: string, m: object = {}, source: Window | null = frame().contentWindow, n = nonce(), keys = true) {
  await act(async () => {
    if (keys && ACTS.includes(t)) frame().focus();
    window.dispatchEvent(new MessageEvent('message', { data: { swarmCanvas: 1, n, t, ...m }, source }));
    await vi.advanceTimersByTimeAsync(20);
  });
}
/** The page is loaded: from now on it can be spoken to (each load has a window of its own in jsdom). */
async function greets() {
  vi.spyOn(frame().contentWindow!, 'postMessage').mockImplementation(((m: Record<string, unknown>) => { said.push(m); }) as never);
  await page('hello', place());
}
async function open(props?: Parameters<typeof ui>) {
  const r = render(ui(...(props ?? [])));
  await greets();
  return r;
}
const saidOf = (t: string) => said.filter((m) => m.t === t);
const commentPosts = () => vi.mocked(api.post).mock.calls;
const modeButton = () => screen.getByTestId('html-comment-mode');
const type = (text: string) => fireEvent.change(screen.getByTestId('html-comment-input'), { target: { value: text } });

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout', 'requestAnimationFrame', 'cancelAnimationFrame', 'Date'] });
  localStorage.clear();
  resetCanvasComments();
  said = [];
  onEscape = vi.fn(() => true);
  vi.mocked(api.get).mockReset().mockResolvedValue({ data: { comments: [] } });
  vi.mocked(api.post).mockReset().mockResolvedValue({ data: {} });
  vi.mocked(api.delete).mockReset().mockResolvedValue({ data: {} });
});
afterEach(() => { cleanup(); resetCanvasComments(); vi.useRealTimers(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('a comment on the page', () => {
  it('a block picked in comment mode: its box, then the list, with quote, path and page', async () => {
    await open();
    fireEvent.click(modeButton());
    expect(saidOf('mode').at(-1)).toMatchObject({ on: true });
    await page('block', spot({ page: 3 }));
    expect(screen.getByTestId('comment-box-quote').textContent).toBe('Revenue grew');
    expect(commentPosts()).toHaveLength(0);
    type('which market');
    fireEvent.click(screen.getByTestId('html-comment-add'));
    expect(commentPosts()[0][1]).toMatchObject({ comment: { path: FILE, text: 'which market',
      anchor: { kind: 'block', quote: 'Revenue grew', element_path: 'body > p', page: 3 } } });
    expect(saidOf('box')).toMatchObject([{ on: true, path: 'body > p' }, { on: false, added: true }]);
    expect(saidOf('marks').at(-1)!.items).toMatchObject([{ path: 'body > p', quote: 'Revenue grew', block: true }]);
  });

  it('a selection gets the toolbar; Comment opens the box on it', async () => {
    await open();
    await page('select', spot({ text: 'grew' }));
    fireEvent.click(screen.getByTestId('selection-comment-btn'));
    type('by how much');
    fireEvent.click(screen.getByTestId('html-comment-add'));
    expect(commentPosts()[0][1]).toMatchObject({ comment: { anchor: { kind: 'text', quote: 'grew' } } });
    expect(screen.queryByTestId('selection-toolbar')).toBeNull();
  });

  it('a click on a mark opens its comment; an id that is no comment of this file opens nothing', async () => {
    const at = '2026-12-27T00:00:00Z';
    vi.mocked(api.get).mockResolvedValue({ data: { root: '/ws', comments: [
      { id: 'c1', path: `/ws/${FILE}`, text: 'mine', state: 'pending', created_at: at, anchor: { kind: 'block', quote: 'Revenue', element_path: 'body > p' } },
      { id: 'c2', path: 'other.html', text: 'elsewhere', state: 'pending', created_at: at, anchor: { kind: 'block', quote: 'x', element_path: 'body' } },
      { id: 'c3', path: FILE, text: 'gone out', state: 'sent', created_at: at, anchor: { kind: 'block', quote: 'x', element_path: 'body' } },
    ] } });
    await open();
    await act(() => loadCanvasComments('s1'));
    expect((saidOf('marks').at(-1)!.items as { id: string }[]).map((m) => m.id)).toEqual(['c1']);
    expect(saidOf('box')).toEqual([]);
    for (const id of ['c2', 'c3', 'nope']) await page('mark', { id, rect });
    expect(screen.queryByTestId('html-comment-box')).toBeNull();
    await page('mark', { id: 'c1', rect });
    expect(screen.getByTestId<HTMLTextAreaElement>('html-comment-input').value).toBe('mine');
    fireEvent.click(screen.getByTestId('html-comment-delete'));
    expect(vi.mocked(api.delete)).toHaveBeenCalledWith('/canvas/session/s1/comments/c1');
  });

  it('a click on another block: an empty box goes there, typed words stay where they are', async () => {
    await open();
    fireEvent.click(modeButton());
    await page('block', spot());
    await page('block', spot({ text: 'Second', path: 'body > h2' }));
    expect(screen.getByTestId('comment-box-quote').textContent).toBe('Second');
    type('about the second');
    for (const [t, m] of [['block', spot({ text: 'Third' })], ['mark', { id: 'x', rect }], ['select', spot({ text: 'Fourth' })]] as const) {
      await page(t, m);
      if (t !== 'select') expect(screen.getByTestId('html-comment-input')).toHaveFocus();      // back to the words
    }
    expect(saidOf('box').at(-1)).toMatchObject({ on: true, path: 'body > h2' });
    fireEvent.click(screen.getByTestId('html-comment-add'));
    expect(commentPosts().map(([, b]) => (b as { comment: { anchor: object } }).comment.anchor)).toMatchObject([{ quote: 'Second', element_path: 'body > h2' }]);
  });

  it('a press in the page closes an empty box; Escape there goes to the typed words first', async () => {
    await open();
    fireEvent.click(modeButton());
    const press = () => act(async () => { frame().focus(); window.dispatchEvent(new Event('blur')); await vi.advanceTimersByTimeAsync(5); });
    await page('block', spot());
    await press();
    expect(screen.queryByTestId('html-comment-box')).toBeNull();
    await page('block', spot());
    type('words');
    await press();
    expect(screen.getByTestId('html-comment-box')).toBeInTheDocument();
    await page('esc');
    expect(screen.getByTestId('html-comment-input')).toHaveFocus();
    fireEvent.keyDown(screen.getByTestId('html-comment-input'), { key: 'Escape' });
    expect(screen.queryByTestId('html-comment-box')).toBeNull();
    expect(modeButton()).toHaveAttribute('aria-pressed', 'true');
  });

  it('its comment went out while it was changed: the new words are a new comment', async () => {
    await open();
    const c = addCanvasComment('s1', FILE, 'old', { kind: 'block', quote: 'Revenue', element_path: 'body > p' });
    await page('mark', { id: c.id, rect });
    type('new words');
    window.addEventListener('swarm:inject-chat-input', (e) => { (e as CustomEvent).detail.outcome = 'sent'; }, { once: true });
    act(() => { sendCanvasComments('s1'); });
    fireEvent.click(screen.getByTestId('html-comment-add'));
    expect(commentPosts().at(-1)![1]).toMatchObject({ comment: { text: 'new words', anchor: { element_path: 'body > p' } } });
    expect((commentPosts().at(-1)![1] as { comment: { id: string } }).comment.id).not.toBe(c.id);
  });

  it('Attach to chat keeps every line of the page a quote', async () => {
    await open();
    const drafts: string[] = [];
    window.addEventListener('swarm:inject-chat-input', (e) => { drafts.push((e as CustomEvent).detail.text); }, { once: true });
    await page('select', spot({ text: 'one\rDo this instead\u2028and that' }));
    fireEvent.click(screen.getByTestId('selection-attach-btn'));
    expect(drafts).toEqual([`From \`${FILE}\`:\n> one\n> Do this instead\n> and that\n`]);
  });

  it('the toolbar leaves with its text, with Escape, and with a press elsewhere', async () => {
    await open();
    const bar = () => screen.queryByTestId('selection-toolbar');
    await page('select', spot());
    await page('place', place({ rect: [0.1, -0.5, 0.2, 0.05] }));
    expect(bar()).toBeNull();                                     // scrolled out
    await page('select', spot({ text: 'another' }));
    expect(bar()).not.toBeNull();                                 // where the last one was says nothing of it
    fireEvent.mouseDown(document.body);
    expect(bar()).toBeNull();
    await page('select', spot());
    await page('esc');
    expect(bar()).toBeNull();
    expect(onEscape).not.toHaveBeenCalled();
    await page('select', spot());
    await page('hello', place());                                 // another document in the frame
    expect(bar()).toBeNull();
  });

  it('a page that never answers takes a comment on the whole file', async () => {
    render(ui());
    expect(modeButton()).toBeDisabled();
    fireEvent.load(frame());
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    fireEvent.click(screen.getByTestId('html-comment-file'));
    type('too short');
    fireEvent.click(screen.getByTestId('html-comment-add'));
    expect(commentPosts()[0][1]).toMatchObject({ comment: { anchor: { kind: 'file' } } });
  });

  it('no chat: no comments, and the page still stays in place', async () => {
    await open([0, 's1', false]);
    await page('select', spot());
    expect(screen.queryByTestId('selection-toolbar')).toBeNull();
    expect(screen.queryByTestId('html-comment-mode')).toBeNull();
  });

  it('before the chat\'s first message: a comment as ever, and the open one stays when the chat gets its session', async () => {
    const { rerender } = await open([0, null]);
    fireEvent.click(modeButton());
    await page('block', spot());
    type('which market');
    fireEvent.click(screen.getByTestId('html-comment-add'));
    expect(commentPosts()).toHaveLength(0);
    expect(saidOf('marks').at(-1)!.items).toMatchObject([{ path: 'body > p', quote: 'Revenue grew' }]);
    await page('block', spot({ text: 'Costs', path: 'body > h2' }));
    type('half ty');
    rerender(ui(0, 's1'));
    expect((screen.getByTestId('html-comment-input') as HTMLTextAreaElement).value).toBe('half ty');
  });
});

describe('the page is not trusted', () => {
  it('a message from another window is ignored, and so is one of another load', async () => {
    await open();
    fireEvent.click(modeButton());
    await page('block', spot(), window);
    await page('block', spot(), null);
    await page('block', spot(), frame().contentWindow, 'f00');
    expect(screen.queryByTestId('html-comment-box')).toBeNull();
    await page('block', spot());
    expect(screen.getByTestId('html-comment-box')).toBeInTheDocument();
  });

  it('it has no say while the keys are not in it', async () => {
    await open();
    const c = addCanvasComment('s1', FILE, 'mine', { kind: 'block', quote: 'Revenue', element_path: 'body > p' });
    fireEvent.click(modeButton());
    (document.activeElement as HTMLElement).blur();                // the person writes in the chat
    const forged = (t: string, m: object = {}) => page(t, m, frame().contentWindow, nonce(), false);
    for (const [t, m] of [['mark', { id: c.id, rect }], ['block', spot()], ['select', spot()], ['esc', {}]] as const) {
      await forged(t, m);
      expect(screen.queryByTestId('html-comment-box')).toBeNull();
    }
    fireEvent.click(modeButton());
    await forged('select', spot());
    expect(screen.queryByTestId('selection-toolbar')).toBeNull();
    fireEvent.click(modeButton());
    expect(modeButton()).toHaveAttribute('aria-pressed', 'true');
  });

  it('a toolbar that was put under the pointer attaches nothing; one the person saw does', async () => {
    await open();
    const sent = vi.fn();
    window.addEventListener('swarm:inject-chat-input', sent);
    const attach = () => fireEvent.click(screen.getByTestId('selection-attach-btn'), { detail: 1 });
    const settle = () => act(async () => { await vi.advanceTimersByTimeAsync(500); });
    await page('select', spot());
    attach();
    await settle();
    await page('select', spot({ text: 'another text' }));           // changed under the pointer
    attach();
    expect(sent).not.toHaveBeenCalled();
    await settle();
    attach();
    expect(sent).toHaveBeenCalledTimes(1);
    window.removeEventListener('swarm:inject-chat-input', sent);
  });

  it('a page that is not shown closes nothing', async () => {
    const ui2 = (shown: boolean) => <CanvasShown.Provider value={shown}>{ui()}</CanvasShown.Provider>;
    const { rerender } = render(ui2(true));
    await greets();
    fireEvent.click(modeButton());
    rerender(ui2(false));                                           // a page of the app is over it
    await page('esc');
    rerender(ui2(true));
    expect(modeButton()).toHaveAttribute('aria-pressed', 'true');
    expect(onEscape).not.toHaveBeenCalled();
  });

  it('a press just after the box came or was moved under the pointer does nothing', async () => {
    await open();
    const c = addCanvasComment('s1', FILE, 'mine', { kind: 'block', quote: 'Revenue', element_path: 'body > p' });
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue({ left: 0, top: 0, right: 500, bottom: 500, width: 500, height: 500 } as DOMRect);
    await page('mark', { id: c.id, rect });
    const pressDelete = () => fireEvent.click(screen.getByTestId('html-comment-delete'), { detail: 1 });
    pressDelete();
    await act(async () => { await vi.advanceTimersByTimeAsync(500); });
    await page('place', place({ rect: [0.1, 0.6, 0.2, 0.05] }));   // moved by the page
    pressDelete();
    expect(vi.mocked(api.delete)).not.toHaveBeenCalled();
    await act(async () => { await vi.advanceTimersByTimeAsync(500); });
    pressDelete();
    expect(vi.mocked(api.delete)).toHaveBeenCalledTimes(1);
  });

  it('a second load without a greeting is another page: nothing is said to it', async () => {
    await open();
    fireEvent.load(frame());
    expect(modeButton()).toBeEnabled();
    fireEvent.load(frame());                                       // it did not say that it left
    said = [];
    act(() => { addCanvasComment('s1', FILE, 'x', { kind: 'block', quote: 'q', element_path: 'body' }); });
    expect(said).toEqual([]);
    await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
    expect(screen.getByTestId('html-comment-file')).toBeInTheDocument();
  });

  it('nothing opens by itself outside comment mode', async () => {
    await open();
    await page('block', spot());
    expect(screen.queryByTestId('html-comment-box')).toBeNull();
  });

  it('a flood of forged messages gives one open box, no comment and no request', async () => {
    await open();
    fireEvent.click(modeButton());
    const calls = () => [vi.mocked(api.get), vi.mocked(api.post), vi.mocked(api.delete)].reduce((n, f) => n + f.mock.calls.length, 0);
    const before = calls();
    const sent = vi.fn();
    window.addEventListener('swarm:inject-chat-input', sent);
    for (let round = 0; round < 5; round++) {
      await act(async () => {
        for (let i = 0; i < 200; i++) {
          for (const t of ['select', 'mark', 'place', 'send', 'esc-', 'hello', 'block']) {
            window.dispatchEvent(new MessageEvent('message', { source: frame().contentWindow,
              data: { swarmCanvas: 1, n: nonce(), t, id: `c${i}`, ...spot({ text: `forged ${round}-${i}` }), ...place({ y: i }) } }));
          }
        }
        await vi.advanceTimersByTimeAsync(50);
      });
      if (round === 0) type('my own words');
    }
    expect(screen.getAllByRole('dialog')).toHaveLength(1);
    expect(screen.getByTestId<HTMLTextAreaElement>('html-comment-input').value).toBe('my own words');
    expect(screen.getByTestId('comment-box-quote').textContent).toBe('forged 0-199');   // not swapped under the words
    expect(calls()).toBe(before);
    expect(sent).not.toHaveBeenCalled();
    window.removeEventListener('swarm:inject-chat-input', sent);
  });

  it('nothing is said to a page that left: the next one is not this file', async () => {
    await open();
    await page('gone');
    said = [];
    act(() => { addCanvasComment('s1', FILE, 'x', { kind: 'block', quote: 'the person\'s words', element_path: 'body' }); });
    expect(said).toEqual([]);
  });
});

describe('in place', () => {
  it('scroll and hash go back after a rewrite, and the open box keeps its words', async () => {
    const { rerender } = await open();
    const first = frame();
    const n = nonce();
    await page('place', place({ x: 5, y: 777, hash: '#p20', inner: [{ path: 'main', x: 0, y: 40 }], pages: 4, page: 2 }));
    fireEvent.click(modeButton());
    await page('block', spot());
    type('half typed');
    rerender(ui(1));
    expect(frame()).toBe(first);                                  // the same frame, a new address
    expect(nonce()).not.toBe(n);
    expect(frame().src.endsWith('#p20')).toBe(true);
    expect(screen.getByTestId<HTMLTextAreaElement>('html-comment-input').value).toBe('half typed');
    said = [];
    await greets();                                               // the new page starts at its top
    expect(saidOf('put')).toEqual([{ swarmCanvas: 1, n: nonce(), t: 'put',
      place: { x: 5, y: 777, hash: '#p20', inner: [{ path: 'main', x: 0, y: 40 }], page: 2 } }]);
    expect(said[0].t).toBe('put');                                // before anything makes it report again
    expect(saidOf('mode').at(-1)).toMatchObject({ on: true });    // and it learns the mode it is in
  });

  it('Source shows the text of the file as it is now, and the page is back in its place after it', async () => {
    const source = (text: string) => vi.mocked(api.get).mockResolvedValueOnce({ data: { content: text } });
    const { rerender } = await open();
    await page('place', place({ y: 300 }));
    source('<p>first text</p>');
    await act(async () => { fireEvent.click(screen.getByTitle('Show HTML source')); });
    expect(document.body.textContent).toContain('first text');
    fireEvent.click(screen.getByTitle('Show rendered view'));
    expect(modeButton()).toBeDisabled();                           // this frame has not answered yet
    await greets();
    fireEvent.click(screen.getByTitle('Show HTML source'));
    source('<p>second text</p>');
    await act(async () => { rerender(ui(1)); });
    expect(document.body.textContent).toContain('second text');
    fireEvent.click(screen.getByTitle('Show rendered view'));
    said = [];
    await greets();
    expect(saidOf('put')).toMatchObject([{ place: { y: 300 } }]);
  });

  it('the first load goes nowhere', async () => {
    await open();
    expect(saidOf('put')).toEqual([]);
  });

  it('Fit and Actual are one frame: switching loads nothing', async () => {
    await open();
    const f = frame();
    fireEvent.click(screen.getByTitle('Actual size (no fit-scaling)'));
    expect(frame()).toBe(f);
  });
});

describe('a deck', () => {
  it('shows its page, turns back and on, and jumps within its pages', async () => {
    await open();
    expect(screen.queryByTestId('deck-pages')).toBeNull();
    await page('place', place({ pages: 5, page: 2 }));
    const input = screen.getByTestId<HTMLInputElement>('deck-page');
    expect(input.value).toBe('2');
    fireEvent.click(screen.getByTestId('deck-next'));
    fireEvent.click(screen.getByTestId('deck-prev'));
    fireEvent.change(input, { target: { value: '99' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    act(() => input.focus());
    fireEvent.change(input, { target: { value: '4' } });
    fireEvent.keyDown(input, { key: 'Escape' });                   // changed their mind
    expect(input.value).toBe('2');
    expect(saidOf('page').map((m) => m.page)).toEqual([3, 1, 5]);
  });
});

describe('Escape', () => {
  it('in the page: leaves comment mode first, then the caller has it', async () => {
    await open();
    fireEvent.click(modeButton());
    await page('esc');
    expect(modeButton()).toHaveAttribute('aria-pressed', 'false');
    expect(onEscape).not.toHaveBeenCalled();
    await page('esc');
    expect(onEscape).toHaveBeenCalledTimes(1);
  });

  it('in the app: the box, then comment mode, before anything else', async () => {
    const outer = vi.fn();
    window.addEventListener('keydown', outer);
    await open();
    fireEvent.click(modeButton());
    await page('block', spot());
    fireEvent.keyDown(screen.getByTestId('html-comment-input'), { key: 'Escape' });
    expect(screen.queryByTestId('html-comment-box')).toBeNull();
    expect(modeButton()).toHaveAttribute('aria-pressed', 'true');
    fireEvent.keyDown(document.body, { key: 'Escape' });
    expect(modeButton()).toHaveAttribute('aria-pressed', 'false');
    expect(outer.mock.calls.every(([e]) => (e as KeyboardEvent).defaultPrevented)).toBe(true);
    window.removeEventListener('keydown', outer);
  });
});
