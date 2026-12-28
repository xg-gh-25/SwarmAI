/**
 * pageLoad — what the page's first script (backend/templates/canvas/load.js) says of a load.
 *
 * Methodology: the script runs in a frame of jsdom, its errors are events dispatched there, and
 * what it posts goes through the app's reader. jsdom has no sandbox, so a frame whose document
 * is refused is one whose `contentDocument` answers null here; a real one is in the Feature Map
 * walk canvas-page-failed.
 *
 * Questions: is the first failure said once and capped, with why; is what is no failure to load
 * silent (after a press, long after the load, a browser's own notice, an error the page took
 * care of); does a refused frame count without an error, and only when a browser would give it;
 * does it leave the page as it was; does it speak to nobody but the app?
 */
import { readFileSync } from 'node:fs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { MAX_ERROR, readPageMessage } from '../htmlPage';

const N = 'abcdef0123';
const SCRIPT = readFileSync('../backend/templates/canvas/load.js', 'utf8');
type Win = Window & typeof globalThis;

let win: Win;
let said: unknown[];
let ready: DocumentReadyState;
const own = (w: Win) => Object.getOwnPropertyDescriptor(w.HTMLIFrameElement.prototype, 'contentDocument')!;
let before: PropertyDescriptor;

function start({ from = 'http://app', refuse = false } = {}) {
  const frame = document.createElement('iframe');
  document.body.append(frame);
  win = frame.contentWindow as Win;
  const doc = win.document;
  if (refuse) Object.defineProperty(win.HTMLIFrameElement.prototype, 'contentDocument', { ...own(win), get: () => null });
  before = own(win);
  const tag = doc.head.appendChild(doc.createElement('script'));
  tag.setAttribute('data-app', 'http://app');
  Object.defineProperty(doc, 'currentScript', { value: tag, configurable: true });
  Object.defineProperty(doc, 'readyState', { get: () => ready, configurable: true });
  vi.spyOn(win.parent, 'postMessage').mockImplementation(((m: unknown) => { said.push(m); }) as never);
  (win as unknown as { setTimeout: typeof setTimeout }).setTimeout = setTimeout;
  const add = win.addEventListener.bind(win) as typeof win.addEventListener;
  win.addEventListener = ((t: string, l: never, o: never) => { if (t === 'pointerdown') onPress = l; add(t, l, o); }) as never;
  win.Function('location', SCRIPT)({ search: `?path=a&canvas=${N}`, origin: 'http://page', ancestorOrigins: [from], hash: '' });
  expect(tag.isConnected).toBe(false);
}
const heard = () => said.map((m) => readPageMessage(m, N));
const throws = (error: unknown, message = 'Uncaught') => {
  const e = new win.ErrorEvent('error', { error, message, cancelable: true });
  win.dispatchEvent(e);
  return e;
};
const pass = (ms = 5) => vi.advanceTimersByTime(ms);
const load = () => { ready = 'complete'; win.dispatchEvent(new win.Event('load')); };
/** The script's own listener for a press: only a browser makes a trusted event. */
let onPress: (e: { isTrusted: boolean }) => void;

beforeEach(() => { vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] }); said = []; ready = 'loading'; });
afterEach(() => { document.body.replaceChildren(); vi.useRealTimers(); vi.restoreAllMocks(); });

describe('a failure while the page loads', () => {
  it('is said once, with its own words, and the page is as it was', () => {
    start();
    expect(own(win).get).not.toBe(before.get);
    throws(new TypeError('a is null'));
    throws(new TypeError('b is null'));
    pass();
    throws(new TypeError('c is null'));
    pass();
    expect(heard()).toEqual([{ t: 'failed', why: 'script', text: 'TypeError: a is null' }]);
    expect(own(win)).toEqual(before);
  });

  it('it says that the page leaves, once it said that it failed: page.js may never run', () => {
    start();
    win.dispatchEvent(new win.Event('pagehide'));
    expect(said).toEqual([]);
    throws(new Error('x'));
    pass();
    win.dispatchEvent(new win.Event('pagehide'));
    expect(heard().at(-1)).toEqual({ t: 'gone' });
  });

  it('a promise nobody caught counts, and so does an error up to a second after the load', () => {
    start();
    load();
    pass(900);
    win.dispatchEvent(Object.assign(new win.Event('unhandledrejection'), { reason: new RangeError('late') }));
    pass();
    expect(heard()).toEqual([{ t: 'failed', why: 'script', text: 'RangeError: late' }]);
  });

  it.each([
    ['a long one is cut, never in half a character', new Error('\ud83d\ude00'.repeat(400)), (t: string) => t.length <= MAX_ERROR && /\ude00…$/.test(t)],
    ['a thrown word', 'just a word', (t: string) => t === 'Uncaught'],
    ['one that throws when it is read', { get message() { throw new Error('no'); } }, (t: string) => t === ''],
  ])('%s', (_n, error, right) => {
    start();
    throws(error);
    pass();
    const [m] = heard();
    expect(m).toMatchObject({ t: 'failed' });
    expect(right((m as { text: string }).text)).toBe(true);
  });

  it('what the sandbox refuses is told apart', () => {
    start();
    throws(new DOMException("Failed to read the 'localStorage' property", 'SecurityError'));
    pass();
    expect(heard()).toMatchObject([{ why: 'refused', text: expect.stringMatching(/^SecurityError: Failed to read/) }]);
  });
});

describe('what is no failure to load', () => {
  it.each([
    ['long after the load', () => { load(); pass(1001); throws(new Error('x')); }],
    ['a notice of the browser itself', () => { throws(null, 'ResizeObserver loop completed with undelivered notifications.'); }],
    ['an error the page took care of', () => { win.addEventListener('error', (e) => e.preventDefault()); throws(new Error('x')); }],
  ])('%s', (_n, happens) => {
    start();
    happens();
    pass();
    expect(said).toEqual([]);
  });

  it('what a press starts while a picture is still on its way; the page\'s own failure after it counts', () => {
    start();
    onPress({ isTrusted: true });
    throws(new Error('of the press'));
    pass();
    expect(said).toEqual([]);
    throws(new Error('of the load'));
    pass();
    expect(heard()).toMatchObject([{ text: 'Error: of the load' }]);
  });

  it('what the person\'s press brought about; a made one ends nothing', () => {
    start();
    load();
    onPress({ isTrusted: true });
    throws(new Error('of the press'));
    pass();
    expect(said).toEqual([]);

    start();
    onPress({ isTrusted: false });
    throws(new Error('of the load'));
    pass();
    expect(heard()).toHaveLength(1);
  });
});

describe('a frame whose document is refused', () => {
  const put = (attrs: Record<string, string>, connected = true) => {
    const f = win.document.createElement('iframe');
    for (const [k, v] of Object.entries(attrs)) f.setAttribute(k, v);
    if (connected) win.document.body.append(f);
    return f;
  };

  it('is said without an error; the page still gets null', () => {
    start({ refuse: true });
    expect(put({ srcdoc: '<p>' }).contentDocument).toBeNull();
    pass();
    expect(heard()).toEqual([{ t: 'failed', why: 'refused', text: 'iframe.contentDocument is null' }]);
  });

  it('not one that a press reads, while a picture is still on its way', () => {
    start({ refuse: true });
    onPress({ isTrusted: true });
    void put({ srcdoc: '<p>' }).contentDocument;
    pass();
    expect(said).toEqual([]);
  });

  it('with the error that comes of it, that one is said', () => {
    start({ refuse: true });
    void put({ srcdoc: '<p>' }).contentDocument;
    throws(new TypeError("Cannot read properties of null (reading 'addEventListener')"));
    pass();
    expect(heard()).toEqual([{ t: 'failed', why: 'refused', text: "TypeError: Cannot read properties of null (reading 'addEventListener')" }]);
  });

  it.each([
    ['of another site', { src: 'https://example.com/' }, true],
    ['the page itself closed off', { srcdoc: '<p>', sandbox: 'allow-scripts' }, true],
    ['that is not in the page yet', { srcdoc: '<p>' }, false],
    ['with an address that is none', { src: 'http://[' }, true],
  ])('not one %s', (_n, attrs, connected) => {
    start({ refuse: true });
    expect(put(attrs as Record<string, string>, connected).contentDocument).toBeNull();
    pass();
    expect(said).toEqual([]);
  });
});

it('in a frame of anyone but the app it says nothing', () => {
  for (const from of ['http://evil', 'null']) {
    start({ from });
    throws(new Error('x'));
    pass();
  }
  expect(said).toEqual([]);
});
