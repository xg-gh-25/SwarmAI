/**
 * reads — which read of the backend goes first.
 *
 * The web view opens six connections to the backend and the backend builds its answers one
 * after the other, so a page that opens while the rest of the app asks for its lists waited
 * for all of them (measured: 0.4 s alone, 12 s among them). Every read of services/api goes
 * through here (`enter`), in one of two lanes:
 *
 * - **page** (every read that says nothing else): what the page on screen shows. It is sent at
 *   once and never waits for the other lane.
 * - **background**: what is read whether or not anybody looks (polls, counts in the nav, what is
 *   read ahead). At most `BACKGROUND_MAX` at a time, and none starts while the page still
 *   loads. After `WAIT_MAX_MS` one goes all the same, so a page whose read hangs never stops
 *   the counts for good; and one that is not answered in `BACKGROUND_TIMEOUT_MS` is given up
 *   (services/api), so two that hang never do either.
 *
 * A read says so with `background` in its axios config: `true`, or the pages it is the content
 * of (`['swarm-out']`: on that page it is a page's read). What is read ahead of a page goes
 * through `readAhead`: its reads wait in the background lane, and go at once when that page is
 * opened meanwhile.
 *
 * `asking(how, fn)` gives every read `fn` starts at once the same config: a query's `signal`,
 * so that a read whose page was left is cancelled (layout/overlayQueries). `slow`: a read that
 * takes long by nature (a draft being written): the page is there without it.
 *
 * What the lanes hold is what services/pageWatch tells when a page takes too long.
 *
 * @exports enter, asking, asked, readAhead, showPage, showPart, shownPage, readsNow,
 *   readName, BACKGROUND_MAX, WAIT_MAX_MS, BACKGROUND_TIMEOUT_MS, type ReadHow
 */
export interface ReadHow {
  signal?: AbortSignal;
  /** read whether or not anybody looks; the pages it is the content of */
  background?: true | readonly string[];
  /** takes long by nature: the page does not wait for it */
  slow?: boolean;
}

export const BACKGROUND_MAX = 2;
export const WAIT_MAX_MS = 10_000;
export const BACKGROUND_TIMEOUT_MS = 60_000;
/** A page's next read follows its last answer: only after this long without one is it loaded. */
const QUIET_MS = 150;

/** A read the page waits for: the page that was on screen when it began. */
export interface PageRead { name: string; at: number; page: string }

/** How a wait for the background lane ended: its turn came, the page it is the content of was
 *  opened, or it was given up. */
type Turn = 'came' | 'page' | 'gone';
interface Waiting { how: ReadHow; at: number; go: (t: Turn) => void }

const pageReads = new Set<PageRead>();
let slowReads = 0;
let background = 0;
let waiting: Waiting[] = [];
let quietFrom = 0;
let timer: ReturnType<typeof setTimeout> | undefined;

// ── the page on screen ──

let page = 'chat';
let part = '';

/** The page on screen (a place's or an overlay's id, `chat`, `swarm-out`). */
export function showPage(name: string): void {
  if (page === name) return;
  page = name;
  part = '';
  pump();
}
/** Where on that page, for the log. */
export function showPart(name: string): void { part = name; }
export const shownPage = (): string => (part ? `${page}/${part}` : page);

const inBackground = ({ background: b }: ReadHow): boolean => b === true || (Array.isArray(b) && !b.includes(page));

// ── the lanes ──

const loading = (now: number): boolean => pageReads.size > 0 || now < quietFrom;

function pump(): void {
  if (timer !== undefined) { clearTimeout(timer); timer = undefined; }
  if (!waiting.length) return;
  const now = performance.now();
  // the page was opened that these are the content of
  for (const w of waiting.filter((x) => !inBackground(x.how))) leaveLine(w).go('page');
  while (waiting.length && background < BACKGROUND_MAX) {
    const w = waiting[0];
    if (loading(now) && (background > 0 || now - w.at < WAIT_MAX_MS)) break;
    background += 1;
    leaveLine(w).go('came');
  }
  if (!waiting.length || background >= BACKGROUND_MAX) return;
  const until = pageReads.size ? waiting[0].at + WAIT_MAX_MS : quietFrom;
  if (until <= now) return;       // its wait is over: it goes when a read ends, which pumps
  timer = setTimeout(() => { timer = undefined; pump(); }, Math.max(20, until - now));
}

function leaveLine(w: Waiting): Waiting {
  waiting = waiting.filter((x) => x !== w);
  return w;
}

/** Wait for a turn in the background lane. */
function turn(how: ReadHow): Promise<Turn> {
  return new Promise((resolve) => {
    const w: Waiting = { how, at: performance.now(), go: resolve };
    how.signal?.addEventListener('abort', () => { leaveLine(w); resolve('gone'); pump(); }, { once: true });
    waiting.push(w);
    pump();
  });
}

const endBackground = () => { background -= 1; pump(); };

/** A read begins: resolves when it may be sent, with what to call when it is over. */
export async function enter(name: string, how: ReadHow): Promise<() => void> {
  if (how.signal?.aborted) return () => undefined;
  if (inBackground(how)) {
    const t = await turn(how);
    if (t !== 'page') return t === 'came' ? once(endBackground) : () => undefined;
  }
  if (how.slow) {
    slowReads += 1;
    return once(() => { slowReads -= 1; });
  }
  const read: PageRead = { name, at: performance.now(), page };
  pageReads.add(read);
  return once(() => {
    pageReads.delete(read);
    if (pageReads.size) return;
    quietFrom = performance.now() + QUIET_MS;
    pump();
  });
}

function once(end: () => void): () => void {
  let ended = false;
  return () => { if (!ended) { ended = true; end(); } };
}

// ── what a read is asked with ──

let how: ReadHow | null = null;

/** Every read `fn` starts before it first waits is asked with `h`. */
export function asking<T>(h: ReadHow, fn: () => T): T {
  const before = how;
  how = { ...before, ...h };
  try {
    return fn();
  } finally {
    how = before;
  }
}
export const asked = (): ReadHow | null => how;

/** Read ahead for the pages `of`: what `fn` asks waits its turn in the background, and is the
 *  page's own once one of them is opened. Each read takes its own place: one held for the
 *  whole of it could wait for a read that waits for that place. */
export const readAhead = <T>(fn: () => Promise<T>, of: true | readonly string[] = true): Promise<T> =>
  asking({ background: of }, fn);

// ── for the log ──

export const readsNow = () => ({ page: [...pageReads], slow: slowReads, background, waiting: waiting.length });

/** What follows these in a route is a name somebody gave. */
const NAMED = new Set(['brains', 'code-intel', 'projects']);

/** A read as the log names it: no query, and nothing that looks like an id or a name
 *  (`GET /inbox/items/:id/draft`). */
export const readName = (url: string): string => url.split('?')[0].split('/')
  .map((s, i, all) => (s === '' || (/^[a-z][a-z-]*$/.test(s) && s.length <= 24 && !NAMED.has(all[i - 1])) ? s : ':id')).join('/');

/** Tests start with nothing held. */
export function _resetReads(): void {
  pageReads.clear();
  waiting = [];
  background = 0; slowReads = 0; quietFrom = 0; page = 'chat'; part = ''; how = null;
  if (timer !== undefined) clearTimeout(timer);
  timer = undefined;
}
