/**
 * htmlPage — the app's side of an HTML page in the Canvas (the page's side is
 * backend/templates/canvas/page.js, and load.js for `failed`; design
 * docs/design/2026-12-27-canvas-review-in-place.md §3).
 *
 * The page runs scripts nobody vetted, in a sandbox that can only post messages, and any of
 * them can post what the page's own script would. So a message is data, never an order:
 *
 * - it counts only when it comes from this frame's window and repeats the number of this
 *   load, and only in the shapes below, every text and number capped (`readPageMessage`);
 * - it can place a selection toolbar, or in comment mode fill the one comment box when none
 *   is open. It never makes, changes or sends a comment, and causes no request: those are
 *   the person's clicks (renderers/HtmlRenderer);
 * - `edit` says which words were double-clicked. The app then reads the file, once, and opens
 *   its own box with what the file says there (pageEdit/): the message names a place, it never
 *   gives a text to show, to replace or to write, and while that box is open it does nothing;
 * - `failed` says that the page's script failed while it loaded. It shows one line of the app's
 *   own words, once a load, whose buttons take no press they came under (usePressGuard), and
 *   tells the agent; its text is shown as text, and called the
 *   page's own wherever it goes;
 * - however many come, the view draws at most once a frame.
 *
 * What the app says goes only to a page that greeted it with the load's number, and stops
 * when the page leaves: it says so, and a second `load` without a greeting says it when it did
 * not. So a page the frame moved on to is neither heard nor told anything, unless the file
 * itself gave it the number. Then it is as good as the file, no more: it hears where the
 * comments are and the file's own words, never what the person wrote.
 *
 * @exports readPageMessage, pageNonce, useHtmlPage, AROUND, MAX_NODE, MAX_ERROR, and the types
 */
import { useCallback, useEffect, useMemo, useRef, useState, type RefObject } from 'react';
import { wellFormed } from '../../utils/wellFormed';
import type { PagePart } from './review/pageCompare';

/** x, y, width, height as fractions of the frame, so its scale and the app zoom are not in it. */
export type PageRect = [number, number, number, number];

/** What the person pointed at in the page. */
export interface PageSpot {
  text: string;
  path: string;
  rect: PageRect;
  page?: number;
}

/** Which text of the page is to be changed: a claim, compared with the file's own source
 *  (pageEdit/pageText). */
export interface PageNode {
  /** Its element, and which of that element's own texts it is, from 0. */
  path: string;
  nth: number;
  text: string;
  /** No other text of the page says the same. */
  alone: boolean;
  /** The letters around it, at most AROUND on each side. */
  before: string;
  after: string;
  /** Its line breaks show as they are (a `<pre>`). */
  lines: boolean;
  /** The double-clicked word, as places in the text that shows. */
  select: [number, number];
}

/** Where the page is; given back to it after a reload. */
export interface PagePlace {
  x: number;
  y: number;
  hash: string;
  inner: { path: string; x: number; y: number }[];
  page?: number;
}

/** What the person did in the page. */
export type PageAct =
  /** `one`: all of it is in one text of the page. */
  | { t: 'select'; spot: PageSpot | null; one?: boolean }
  | { t: 'block'; spot: PageSpot }
  | { t: 'mark'; id: string; rect: PageRect }
  /** Words to change: double-clicked, or what is chosen when the app asks (`edit` below). `spot`:
   *  the block they are in, null when nothing is chosen; `node`: null when it cannot say;
   *  `word`: what is selected there, to be commented on instead. */
  | { t: 'edit'; spot: PageSpot | null; node: PageNode | null; word: string }
  | { t: 'esc' };
export type PageMessage = PageAct
  | { t: 'hello' | 'place'; place: PagePlace; pages: number; rect?: PageRect }
  | ({ t: 'failed' } & PageFailure)
  | { t: 'gone' };

/** The page's script failed while it loaded. `refused`: over something the sandbox does not give
 *  it (storage, a frame's document); `text`: the error's own words, written by the page. */
export interface PageFailure { why: 'script' | 'refused'; text: string }

/** What a round changed: outlined in the page, `at` stronger and brought into view. It names
 *  its own elements and words; nothing of an older version is told to it. */
export interface PageChangesShown { items: PagePart[]; at: PagePart | null }

/** A mark the page draws on a commented element. `block`: the comment is on all of it. */
export interface PageMark { id: string; path: string; quote: string; block: boolean }

type ToPage =
  | { t: 'mode'; on: boolean }
  | { t: 'marks'; items: PageMark[]; label: string; scale: number }
  | ({ t: 'changes' } & PageChangesShown)
  | { t: 'put'; place: PagePlace }
  | { t: 'page'; page: number }
  /** Say what is selected or outlined, as an `edit`. */
  | { t: 'edit' }
  /** The comment box opened on what was picked at `path`, or closed; `added`: with a comment. */
  | { t: 'box'; on: boolean; path?: string; added?: boolean };

const MAX_TEXT = 4000;
const MAX_PATH = 2000;
const MAX_PAGES = 5000;
/** A text longer than this is not changed in place. */
export const MAX_NODE = 20_000;
export const AROUND = 1000;
export const MAX_ERROR = 300;
/** A page that loads itself again under the same address may fail again; one that says so on
 *  and on is not heard. */
const MAX_FAILURES = 3;
/** What nobody sees in a text, so that what the agent reads is what the person can read. */
const UNSEEN = /[\p{Cf}\p{Default_Ignorable_Code_Point}]/gu;
const MAX_PX = 1e8;
const MAX_INNER = 8;
/** How long after its load a page may take to greet: it does so before `load` fires. */
const GREET_MS = 600;

const isNum = (v: unknown, min: number, max: number): v is number => typeof v === 'number' && v >= min && v <= max;
const isText = (v: unknown, max: number): v is string => typeof v === 'string' && v.length <= max;
const isObject = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v);

function readRect(v: unknown): PageRect | null {
  return Array.isArray(v) && v.length === 4 && v.every((n) => isNum(n, -1e4, 1e4)) ? [v[0], v[1], v[2], v[3]] : null;
}
const readPage = (v: unknown) => (Number.isInteger(v) && isNum(v, 1, MAX_PAGES) ? v : undefined);

function readSpot(m: Record<string, unknown>): PageSpot | null {
  const rect = readRect(m.rect);
  if (!rect || !isText(m.text, MAX_TEXT) || !isText(m.path, MAX_PATH)) return null;
  const page = readPage(m.page);
  return { text: wellFormed(m.text), path: wellFormed(m.path), rect, ...(page && { page }) };
}

function readNode(v: unknown): PageNode | null {
  if (!isObject(v) || !isText(v.path, MAX_PATH) || !isText(v.text, MAX_NODE) || !isText(v.before, AROUND) || !isText(v.after, AROUND)) return null;
  if (!v.path || !Number.isInteger(v.nth) || !isNum(v.nth, 0, 1e6)) return null;
  const select = Array.isArray(v.select) ? v.select : [];
  const at = (k: number) => (Number.isInteger(select[k]) && isNum(select[k], 0, MAX_NODE) ? select[k] : 0);
  return { path: v.path, nth: v.nth, text: v.text, alone: v.alone === true, before: v.before, after: v.after, lines: v.lines === true, select: [at(0), Math.max(at(0), at(1))] };
}

function readPlace(m: Record<string, unknown>): PagePlace | null {
  if (!isNum(m.x, -MAX_PX, MAX_PX) || !isNum(m.y, -MAX_PX, MAX_PX) || !Array.isArray(m.inner)) return null;
  const inner = m.inner.slice(0, MAX_INNER).filter((i) => isObject(i) && isText(i.path, MAX_PATH)
    && isNum(i.x, -MAX_PX, MAX_PX) && isNum(i.y, -MAX_PX, MAX_PX))
    .map((i) => ({ path: i.path, x: i.x, y: i.y }));
  const page = readPage(m.page);
  // it becomes the end of this very file's address: printable characters after one `#`
  const hash = isText(m.hash, 500) && /^#[\x21-\x7e]+$/.test(m.hash) ? m.hash : '';
  return { x: m.x, y: m.y, hash, inner, ...(page && { page }) };
}

/** The message, or null for anything that is not one of this load's. */
export function readPageMessage(data: unknown, nonce: string): PageMessage | null {
  if (!isObject(data) || data.swarmCanvas !== 1 || data.n !== nonce) return null;
  switch (data.t) {
    case 'hello':
    case 'place': {
      const place = readPlace(data);
      const rect = readRect(data.rect);
      return place && { t: data.t, place, pages: readPage(data.pages) ?? 0, ...(rect && { rect }) };
    }
    case 'select':
      if (data.text === '') return { t: 'select', spot: null };
      { const spot = readSpot(data); return spot && { t: 'select', spot, ...(data.one === true && { one: true }) }; }
    case 'block': { const spot = readSpot(data); return spot && { t: 'block', spot }; }
    case 'edit': {
      if (data.text === '') return { t: 'edit', spot: null, node: null, word: '' };
      const spot = readSpot(data);
      return spot && { t: 'edit', spot, node: readNode(data.node), word: isText(data.word, MAX_TEXT) ? wellFormed(data.word) : '' };
    }
    case 'mark': {
      const rect = readRect(data.rect);
      return rect && isText(data.id, 64) ? { t: 'mark', id: data.id, rect } : null;
    }
    case 'esc': return { t: 'esc' };
    case 'gone': return { t: 'gone' };
    case 'failed':
      return (data.why === 'script' || data.why === 'refused') && isText(data.text, MAX_ERROR)
        ? { t: 'failed', why: data.why, text: wellFormed(data.text).replace(UNSEEN, '').replace(/[\s\p{Cc}]+/gu, ' ').trim() } : null;
    default:
      return null;
  }
}

/** A new load's number. */
export function pageNonce(): string {
  return Array.from(crypto.getRandomValues(new Uint8Array(12)), (b) => b.toString(16).padStart(2, '0')).join('');
}

/** `waiting`: loading; `alive`: its script answered; `mute`: it never did (its own policy
 *  blocks the script, it is not this page any more). */
export type PageLink = 'waiting' | 'alive' | 'mute';

export interface HtmlPage {
  link: PageLink;
  /** Grows with every greeting: a page that greets again knows nothing it was told before. */
  greeted: number;
  /** A deck's pages, 0 when it is none; `page` is the one shown (1-based). */
  pages: number;
  page: number;
  /** Where the thing under comment is now, once it moved. */
  rect: PageRect | null;
  /** Its script failed while it loaded: the first time it said so, until the next load. */
  failed: PageFailure | null;
  /** Say something to the page; nothing happens unless it is `alive`. */
  say: (m: ToPage) => void;
  /** The frame's `load`. */
  onLoad: () => void;
  /** Where the page was when it last said so. */
  place: RefObject<PagePlace | null>;
}

interface View { nonce: string; link: PageLink; greeted: number; pages: number; page: number; rect: PageRect | null; failed: PageFailure | null }

const fresh = (nonce: string, link: PageLink): View => ({ nonce, link, greeted: 0, pages: 0, page: 0, rect: null, failed: null });

/**
 * Listen to the page in `frame` loaded with `nonce`. `on` gets what the person did in it
 * (`select`, `block`, `mark`, `edit`, `esc`), at most one a frame, the newest; true when it is what
 * the app's box or toolbar is about from now on.
 */
export function useHtmlPage(
  frame: RefObject<HTMLIFrameElement | null>,
  nonce: string,
  on: (m: PageAct) => boolean,
): HtmlPage {
  const [view, setView] = useState<View>(() => fresh(nonce, 'waiting'));
  const latest = useRef(on);
  latest.current = on;
  const place = useRef<PagePlace | null>(null);
  const alive = useRef(false);
  /** greeted since the last `load` */
  const said = useRef(false);
  const greet = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  const say = useCallback((m: ToPage) => {
    // its origin is opaque, so '*' is the only target there is; `alive` says who is there
    if (alive.current) frame.current?.contentWindow?.postMessage({ swarmCanvas: 1, n: nonce, ...m }, '*');
  }, [frame, nonce]);

  useEffect(() => {
    alive.current = false;
    said.current = false;
    let drawing = 0;
    let next: Partial<View> = {};
    let did: PageAct | null = null;
    let greeted = 0;
    let failed = false;
    let failures = 0;
    const draw = () => {
      drawing = 0;
      const patch = next;
      const act = did;
      next = {};
      did = null;
      setView((v) => {
        const now = { ...(v.nonce === nonce ? v : fresh(nonce, 'waiting')), ...patch };
        return JSON.stringify(now) === JSON.stringify(v) ? v : now;
      });
      // where the last one was says nothing of this one
      if (act && latest.current(act)) setView((v) => (v.rect ? { ...v, rect: null } : v));
    };
    const later = () => { if (!drawing) drawing = requestAnimationFrame(draw); };
    const listen = (e: MessageEvent) => {
      if (!frame.current || e.source !== frame.current.contentWindow) return;
      const m = readPageMessage(e.data, nonce);
      if (!m) return;
      if (m.t === 'gone') {
        alive.current = false;
        failed = false;
        next = { link: 'waiting', failed: null };
      } else if (m.t === 'failed') {
        if (failed || ++failures > MAX_FAILURES) return;
        failed = true;
        next.failed = { why: m.why, text: m.text };
      } else if ('place' in m) {
        if (m.t === 'hello') {
          clearTimeout(greet.current);
          alive.current = true;
          said.current = true;
          Object.assign(next, { link: 'alive', greeted: ++greeted, rect: null });
          // a page that was somewhere before goes back there; the first load stays at its start
          if (place.current) say({ t: 'put', place: place.current });
          else place.current = m.place;
        } else if (alive.current) place.current = m.place;
        Object.assign(next, { pages: m.pages, page: m.place.page ?? 0 }, m.rect && { rect: m.rect });
      } else {
        did = m;
      }
      later();
    };
    window.addEventListener('message', listen);
    return () => {
      window.removeEventListener('message', listen);
      cancelAnimationFrame(drawing);
      clearTimeout(greet.current);
      alive.current = false;
    };
  }, [frame, nonce, say]);

  const onLoad = useCallback(() => {
    clearTimeout(greet.current);
    if (alive.current && said.current) { said.current = false; return; }
    alive.current = false;
    greet.current = setTimeout(() => {
      // what it said of its load stands: a page that failed may have no script of ours at its end
      if (!alive.current) setView((v) => ({ ...fresh(nonce, 'mute'), failed: v.nonce === nonce ? v.failed : null }));
    }, GREET_MS);
  }, [nonce]);

  return useMemo(() => ({ ...(view.nonce === nonce ? view : fresh(nonce, 'waiting')), say, onLoad, place }),
    [view, nonce, say, onLoad]);
}
