/**
 * ImageRenderer — comments on a box of a picture, and the picture behaving as ever without them.
 *
 * Methodology: the real component, store and comment box in jsdom, which lays nothing out: the
 * test says how large the picture's element and its container are (a 1000 × 500 picture in an
 * 800 × 400 room, so 1 screen px is 1/800 of its width when fitted). Where things are really
 * drawn, and the crop's pixels, are checked in a browser (the Feature Map walk
 * canvas-picture-comment).
 *
 * Questions: is the box drawn at 200 % the same one as at 100 %; is a click a small box; does a
 * drag pan, and draw nothing, out of comment mode; do the keys do all of it; does Escape leave
 * the box, then the mode, then nothing of ours; does a number open its comment; do typed words
 * survive a stray press and a rewrite of the file; are there no comments without a chat, nor on
 * an older version; does a comment of the last round lead to its box?
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, act, cleanup } from '@testing-library/react';
import ImageRenderer from '../ImageRenderer';
import { ViewerBarHost } from '../../ViewerBar';
import { CanvasChat } from '../../canvasChat';
import { ReviewContext, type FileReview } from '../../review/fileReview';
import { VersionView } from '../../review/VersionView';
import type { FileVersion } from '../../../../services/canvasVersions';
import api from '../../../../services/api';
import { setRemote } from '../../../../services/remoteSession';
import { addCanvasComment, adoptTabList, resetCanvasComments } from '../../../../services/canvasComments';
import type { CommentAnchor } from '../../../../services/canvasComments';
import { atAppZoom } from '../../../../__tests__/helpers/appZoom';

vi.mock('../../../../services/api', () => ({ default: { get: vi.fn(), post: vi.fn(), delete: vi.fn() } }));
vi.mock('../../../../services/tauri', () => ({ getApiBaseUrl: () => 'http://localhost:18321' }));

const FILE = 'Reports/home.png';
const ROOM = { w: 800, h: 400 };

function ui({ sessionId = 's1' as string | null, chat = true, reload = 0 } = {}) {
  const view = <ViewerBarHost><ImageRenderer filePath={FILE} fileName="home.png" mimeType="image/png" reload={reload} /></ViewerBarHost>;
  return chat ? <CanvasChat.Provider value={{ sessionId, tabId: 't1' }}>{view}</CanvasChat.Provider> : view;
}
const img = () => document.querySelector('img')!;
const stage = () => screen.getByTestId('image-stage');
const loaded = () => fireEvent.load(img());
const mode = () => screen.getByTestId('image-comment-mode');
const type = (text: string) => fireEvent.change(screen.getByTestId('image-comment-input'), { target: { value: text } });
const add = () => fireEvent.click(screen.getByTestId('image-comment-add'));
const saved = () => vi.mocked(api.post).mock.calls.map((c) => (c[1] as { comment: { path: string; text: string; anchor: CommentAnchor } }).comment);
const key = (k: string, more = {}) => fireEvent.keyDown(document.activeElement ?? document.body, { key: k, ...more });
const zoomTo200 = () => { for (let i = 0; i < 10; i++) fireEvent.click(screen.getByTitle('Zoom in')); };
function drag(from: [number, number], to: [number, number]) {
  fireEvent.mouseDown(stage(), { clientX: from[0], clientY: from[1], button: 0 });
  fireEvent.mouseMove(stage(), { clientX: to[0], clientY: to[1] });
  fireEvent.mouseUp(stage(), { clientX: to[0], clientY: to[1] });
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} });
  localStorage.clear();
  resetCanvasComments();
  const px = (name: string, f: (el: HTMLElement) => number) =>
    vi.spyOn(name.startsWith('client') ? Element.prototype : HTMLElement.prototype, name as never, 'get').mockImplementation(function (this: HTMLElement) { return f(this); } as never);
  px('offsetWidth', (el) => (el.tagName === 'IMG' ? ROOM.w : 0));
  px('offsetHeight', (el) => (el.tagName === 'IMG' ? ROOM.h : 0));
  px('clientWidth', () => ROOM.w);
  px('clientHeight', () => ROOM.h);
  vi.spyOn(HTMLImageElement.prototype, 'naturalWidth', 'get').mockReturnValue(1000);
  vi.spyOn(HTMLImageElement.prototype, 'naturalHeight', 'get').mockReturnValue(500);
  vi.mocked(api.get).mockReset().mockResolvedValue({ data: { comments: [] } });
  vi.mocked(api.post).mockReset().mockResolvedValue({ data: {} });
  vi.mocked(api.delete).mockReset().mockResolvedValue({ data: {} });
});
afterEach(() => { cleanup(); resetCanvasComments(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('a box on the picture', () => {
  it('drawn at 200 % has the same fractions as at 100 %', () => {
    render(ui()); loaded();
    fireEvent.click(mode());
    drag([200, 100], [400, 300]);
    type('too tight'); add();
    zoomTo200();
    // twice as large about the middle (400, 200): the same corners are at these places now
    drag([0, 0], [400, 400]);
    type('again'); add();
    expect(saved()[0]).toEqual({ id: expect.any(String), path: FILE, text: 'too tight', anchor: { kind: 'region', box: [0.25, 0.25, 0.25, 0.5], size: [1000, 500] } });
    expect(saved()[1].anchor.box).toEqual(saved()[0].anchor.box);
  });

  it('is drawn on its place at every zoom, with its number', () => {
    addCanvasComment('s1', FILE, 'first', { kind: 'region', box: [0.25, 0.25, 0.25, 0.5], size: [1000, 500] });
    render(ui()); loaded();
    const px = () => { const s = screen.getByTestId('image-box').style; return [s.left, s.top, s.width, s.height].map((v) => Math.round(parseFloat(v)) + 0); };
    expect(px()).toEqual([200, 100, 200, 200]);
    zoomTo200();
    expect(px()).toEqual([0, 0, 400, 400]);
    expect(screen.getByTestId('image-box-number').textContent).toBe('1');
  });

  it('a click is a small box round the point; beside the picture it is nothing', () => {
    render(ui()); loaded();
    fireEvent.click(mode());
    drag([400, 200], [402, 201]);                                 // a hand that shakes is no drag
    type('this one'); add();
    expect(saved()[0].anchor.box).toEqual([0.47, 0.44, 0.06, 0.12]);
    zoomTo200();
    fireEvent.click(screen.getByTitle('Fit to panel'));
    for (let i = 0; i < 5; i++) fireEvent.click(screen.getByTitle('Zoom out'));
    drag([10, 10], [10, 10]);                                     // at 50 % it starts at 200, 100
    expect(screen.queryByTestId('image-comment-box')).toBeNull();
  });

  it('a number opens its comment, also out of comment mode, to change or delete it', async () => {
    addCanvasComment('s1', FILE, 'first', { kind: 'region', box: [0.25, 0.25, 0.25, 0.5], size: [1000, 500] });
    render(ui()); loaded();
    fireEvent.click(screen.getByTestId('image-box-number'));
    expect((screen.getByTestId('image-comment-input') as HTMLTextAreaElement).value).toBe('first');
    type('second'); add();
    await act(async () => {});
    expect(saved().at(-1)).toMatchObject({ text: 'second', anchor: { box: [0.25, 0.25, 0.25, 0.5] } });
    fireEvent.click(screen.getByTestId('image-box-number'));
    fireEvent.click(screen.getByTestId('image-comment-delete'));
    expect(screen.queryByTestId('image-box')).toBeNull();
  });
});

describe('out of comment mode', () => {
  it('at an app zoom a drag pans by what the pointer moved', () => {
    const back = atAppZoom(1.25);
    render(ui()); loaded();
    zoomTo200();
    drag([100, 100], [160, 130]);
    expect(img().style.transform).toMatch(/^translate\(48px, 24px\)/);
    back();
  });

  it('a drag pans the picture and makes no box', () => {
    render(ui()); loaded();
    zoomTo200();
    drag([100, 100], [160, 130]);
    expect(img().style.transform).toMatch(/^translate\(60px, 30px\) scale\(2(\.0+1)?\)$/);
    expect(screen.queryByTestId('image-comment-box')).toBeNull();
    expect(screen.queryByTestId('image-box-new')).toBeNull();
    fireEvent.click(mode());
    key(' ');                                                     // held: to another part, without leaving the mode
    drag([100, 100], [110, 100]);
    expect(screen.queryByTestId('image-comment-box')).toBeNull();
    drag([110, 100], [100, 100]);
    fireEvent.keyUp(stage(), { key: ' ' });
    drag([100, 100], [200, 200]);                                 // and in it, it does not pan
    expect(img().style.transform).toMatch(/^translate\(60px, 30px\) scale\(2(\.0+1)?\)$/);
    expect(screen.getByTestId('image-comment-box')).toBeTruthy();
  });
});

describe('by keyboard', () => {
  it('Enter puts a box, arrows move it, Shift+arrows size it, Enter comments', () => {
    render(ui()); loaded();
    fireEvent.click(mode());
    expect(document.activeElement).toBe(stage());
    key('ArrowRight');
    expect(screen.queryByTestId('image-box-new')).toBeNull();     // nothing to move yet
    key('Enter');
    key('ArrowRight'); key('ArrowDown'); key('ArrowRight', { shiftKey: true }); key('ArrowUp', { shiftKey: true });
    key('Enter');
    expect(document.activeElement).toBe(screen.getByTestId('image-comment-input'));
    type('here'); add();
    const [x, y, w, h] = saved()[0].anchor.box!;
    expect([x, y, w, h].map((v) => +v.toFixed(4))).toEqual([0.3433, 0.3533, 0.3433, 0.3133]);
    expect(document.activeElement).toBe(stage());                 // on to the next one
  });

  it('Escape leaves the box, then the mode, then goes to what is under it', () => {
    const under = vi.fn();
    window.addEventListener('keydown', under);
    render(ui()); loaded();
    fireEvent.click(mode());
    key('Enter'); key('Enter');
    expect(screen.getByTestId('image-comment-box')).toBeTruthy();
    key('Escape');
    expect(screen.queryByTestId('image-comment-box')).toBeNull();
    expect(mode().getAttribute('aria-pressed')).toBe('true');
    expect(screen.getByTestId('image-box-new')).toBeTruthy();     // what the arrows did is not lost
    key('Escape');
    expect(screen.queryByTestId('image-box-new')).toBeNull();
    expect(mode().getAttribute('aria-pressed')).toBe('true');
    under.mockClear();
    key('Escape');
    expect(mode().getAttribute('aria-pressed')).toBe('false');
    expect(under).not.toHaveBeenCalled();
    key('Escape');
    expect(under).toHaveBeenCalledTimes(1);
    window.removeEventListener('keydown', under);
  });
});

describe('typed words', () => {
  it('stay when the zoom in the bar is used to look closer', () => {
    render(ui()); loaded();
    fireEvent.click(mode());
    drag([200, 100], [400, 300]);
    type('half a sentence');
    fireEvent.mouseDown(screen.getByTitle('Zoom in'));
    fireEvent.click(screen.getByTitle('Zoom in'));
    expect((screen.getByTestId('image-comment-input') as HTMLTextAreaElement).value).toBe('half a sentence');
    expect(img().style.transform).toContain('scale(1.1)');
  });

  it('stay when the picture is pressed or written again; an empty box goes to the new place', () => {
    const { rerender } = render(ui()); loaded();
    fireEvent.click(mode());
    drag([200, 100], [400, 300]);
    type('half a sentence');
    drag([500, 100], [600, 200]);
    expect((screen.getByTestId('image-comment-input') as HTMLTextAreaElement).value).toBe('half a sentence');
    const before = img().src;
    rerender(ui({ reload: 1 })); loaded();
    expect(img().src).not.toBe(before);                           // really asked for again
    add();
    expect(saved()).toHaveLength(1);
    expect(saved()[0].anchor.box).toEqual([0.25, 0.25, 0.25, 0.5]);
    drag([200, 100], [400, 300]);
    drag([400, 100], [600, 300]);
    type('there'); add();
    expect(saved()[1].anchor.box).toEqual([0.5, 0.25, 0.25, 0.5]);
  });
});

it('before the chat\'s first message a box and its comment are there, and stay when it gets its session', async () => {
  const { rerender } = render(ui({ sessionId: null })); loaded();
  fireEvent.click(mode());
  drag([200, 100], [400, 300]);
  type('too tight'); add();
  expect(vi.mocked(api.post)).not.toHaveBeenCalled();
  expect(screen.getByTestId('image-box-number').textContent).toBe('1');
  adoptTabList('s1', 't1');
  rerender(ui());
  await act(async () => {});
  expect(screen.getByTestId('image-box-number').textContent).toBe('1');
  expect(saved()).toMatchObject([{ path: FILE, text: 'too tight', anchor: { kind: 'region', box: [0.25, 0.25, 0.25, 0.5] } }]);
});

describe('where comments are not kept', () => {
  it('no chat: no button; a Hive\'s: a button that says why', () => {
    const { rerender } = render(ui({ chat: false })); loaded();
    expect(screen.queryByTestId('image-comment-mode')).toBeNull();
    expect(screen.queryByTestId('image-comment-off')).toBeNull();
    const hive = '11111111-2222-4333-8444-555555555555';
    setRemote(hive);
    rerender(ui({ sessionId: hive }));
    expect(screen.queryByTestId('image-comment-mode')).toBeNull();
    expect(screen.getByTestId('image-comment-off').title).toMatch(/on a Hive/);
    setRemote(null);
  });

  it('a comment on another picture is not drawn on this one', async () => {
    addCanvasComment('s1', 'Reports/other.png', 'x', { kind: 'region', box: [0, 0, 1, 1], size: [10, 10] });
    render(ui()); loaded();
    await act(async () => {});
    expect(screen.queryByTestId('image-box')).toBeNull();
  });
});

describe('after a round', () => {
  const comment = (box?: number[]) => ({ comment: { path: FILE, anchor: { kind: box ? 'region' : 'file', box } }, n: 1 });
  const seen = () => screen.queryByTestId('image-box-seen');

  it('a comment of the last round leads to its box, also out of view, and is pointed at for a moment', () => {
    vi.useFakeTimers();
    try {
      const went = vi.fn();
      const show = (goTo: unknown) => <ReviewContext.Provider value={{ goTo, went } as unknown as FileReview}>{ui()}</ReviewContext.Provider>;
      const { rerender } = render(show(null)); loaded();
      zoomTo200();                                                   // 1600 × 800 about the middle: the corner is out of view
      rerender(show(comment([0, 0, 0.1, 0.1])));
      expect(went).toHaveBeenCalledTimes(1);
      expect(['left', 'top', 'width', 'height'].map((k) => Math.round(parseFloat(seen()!.style[k as 'left'])))).toEqual([0, 0, 160, 80]);
      act(() => { vi.advanceTimersByTime(3000); });
      expect(seen()).toBeNull();
      rerender(show(comment()));                                     // on the whole picture: it is there
      expect(went).toHaveBeenCalledTimes(2);
      expect(seen()).toBeNull();
    } finally { vi.useRealTimers(); }
  });

  it('an older version of a picture is only looked at', async () => {
    const version = { id: 'v'.repeat(8), n: 1, size: 1 } as unknown as FileVersion;
    const review = { session: 's1', path: FILE, file: null, running: false, focusMenu: { current: false }, see: vi.fn() } as unknown as FileReview;
    render(
      <CanvasChat.Provider value={{ sessionId: 's1', tabId: 't1' }}><ReviewContext.Provider value={review}><ViewerBarHost>
        <VersionView review={review} version={version} viewType="image" fileName="home.png" unsaved={false} readOnly={false} onRestored={vi.fn()} />
      </ViewerBarHost></ReviewContext.Provider></CanvasChat.Provider>);
    await screen.findByTestId('image-stage');
    loaded();
    expect(img().src).toContain(version.id);
    expect(screen.queryByTestId('image-comment-mode')).toBeNull();
    expect(screen.queryByTestId('image-comment-off')).toBeNull();
  });
});
