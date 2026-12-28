/** Which read of the backend goes first (services/reads, through the one API client).
 *
 *  Questions: does a page's read ever wait for a background one, whatever is out; how many
 *  background reads are out at once, and do they wait while the page loads; does a page whose
 *  read hangs stop them for good; is a poll the page's own read on the page it is the content of,
 *  also when it was already waiting; is a read whose page was left given up, waiting or sent;
 *  does what is read ahead wait like the rest, go with its page, and never lock the others out; is a
 *  background read that never answers given up; does a write wait for nothing? */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import axios from 'axios';
import api from '../api';
import { _resetReads, asking, BACKGROUND_TIMEOUT_MS, enter, readAhead, readName, readsNow, showPage, WAIT_MAX_MS } from '../reads';

/** Every request the client sent, answered when the test says so. */
interface Sent { url: string; answer: () => void; fail: () => void; late: () => void; aborted: boolean; timeout: number }
let sent: Sent[];
const out = () => sent.map((s) => s.url);
const flush = async () => { for (let i = 0; i < 12; i += 1) await Promise.resolve(); };
const pass = async (ms: number) => { await vi.advanceTimersByTimeAsync(ms); await flush(); };
const real = XMLHttpRequest;

beforeEach(() => {
  vi.useFakeTimers();
  _resetReads();
  sent = [];
  // the lowest there is: what the browser would put on a connection
  vi.stubGlobal('XMLHttpRequest', class {
    status = 0; readyState = 0; responseText = ''; response = ''; timeout = 0; responseURL = '';
    onloadend: (() => void) | null = null; onabort: (() => void) | null = null; onerror: (() => void) | null = null;
    ontimeout: (() => void) | null = null;
    upload = { addEventListener: () => undefined };
    private url = '';
    private me: Sent | null = null;
    open(_m: string, url: string) { this.url = url.replace(/^.*\/api/, ''); }
    setRequestHeader() { /* not looked at */ }
    getAllResponseHeaders() { return 'content-length: 2048\r\n'; }
    addEventListener() { /* no progress */ }
    abort() { if (this.me) this.me.aborted = true; }
    send() {
      const end = (status: number) => { this.status = status; this.readyState = 4; this.responseText = '{}'; this.response = '{}'; this.onloadend?.(); };
      this.me = { url: this.url, aborted: false, timeout: this.timeout, answer: () => end(200), fail: () => end(500), late: () => this.ontimeout?.() };
      sent.push(this.me);
    }
  });
});
afterEach(() => { vi.useRealTimers(); vi.stubGlobal('XMLHttpRequest', real); });
const answer = async (url: string) => { sent.find((s) => s.url === url)!.answer(); await flush(); };

describe('the lanes', () => {
  it('a page read goes at once, however much is out in the background', async () => {
    for (const n of [1, 2, 3, 4]) void api.get(`/bg${n}`, { background: true });
    await flush();
    expect(out()).toEqual(['/bg1', '/bg2']);
    for (const n of [1, 2, 3, 4, 5]) void api.get(`/page${n}`);
    await flush();
    expect(out()).toEqual(['/bg1', '/bg2', '/page1', '/page2', '/page3', '/page4', '/page5']);
  });

  it('background reads wait while the page loads, also between two of its reads, then go two at a time', async () => {
    void api.get('/page1');
    await flush();
    for (const n of [1, 2, 3]) void api.get(`/bg${n}`, { background: true });
    await pass(3000);
    expect(out()).toEqual(['/page1']);
    await answer('/page1');
    await pass(50);
    void api.get('/page2');                       // what the first answer led to
    await pass(1000);
    expect(out()).toEqual(['/page1', '/page2']);
    await answer('/page2');
    await pass(200);
    expect(out().slice(2)).toEqual(['/bg1', '/bg2']);
    await answer('/bg1');
    expect(out().slice(2)).toEqual(['/bg1', '/bg2', '/bg3']);
  });

  it('a page read that hangs holds them back for a while, not for good: then one at a time', async () => {
    void api.get('/hangs');
    await flush();
    for (const n of [1, 2]) void api.get(`/bg${n}`, { background: true });
    await pass(WAIT_MAX_MS - 100);
    expect(out()).toEqual(['/hangs']);
    await pass(200);
    expect(out()).toEqual(['/hangs', '/bg1']);
    await answer('/bg1');
    expect(out()).toEqual(['/hangs', '/bg1', '/bg2']);
  });

  it('two background reads that never answer are given up, and the others go on', async () => {
    const hung = [1, 2].map((n) => api.get(`/hangs${n}`, { background: true }).catch((e: { code?: string }) => e.code));
    void api.get('/bg', { background: true });
    await flush();
    expect(sent.map((s) => s.timeout)).toEqual([BACKGROUND_TIMEOUT_MS, BACKGROUND_TIMEOUT_MS]);
    sent[0].late();
    expect(await hung[0]).toBe('SERVICE_UNAVAILABLE');      // as any read that was not answered
    expect(out()).toEqual(['/hangs1', '/hangs2', '/bg']);
    void api.get('/page');
    await flush();
    expect(sent[3].timeout).toBe(0);              // a page's own read has no such limit
    showPage('swarm-out');
    void api.get('/runs', { background: ['swarm-out'] });
    await flush();
    expect(sent[4].timeout).toBe(BACKGROUND_TIMEOUT_MS);      // a poll has, on its own page too
  });

  it('a page read that hangs costs no timer once the wait is over', async () => {
    void api.get('/hangs');
    await flush();
    for (const n of [1, 2]) void api.get(`/bg${n}`, { background: true });
    await pass(WAIT_MAX_MS + 100);
    const timers = vi.spyOn(globalThis, 'setTimeout');
    await pass(2000);
    expect(timers).not.toHaveBeenCalled();
    timers.mockRestore();
  });

  it('a read that failed gives its place back', async () => {
    void api.get('/page').catch(() => undefined);
    await flush();
    void api.get('/bg', { background: true });
    sent[0].fail();
    await pass(200);
    expect(out()).toEqual(['/page', '/bg']);
    expect(readsNow().page).toEqual([]);
  });

  it('a slow read goes at once and holds nothing back', async () => {
    void api.get('/draft', { slow: true });
    void api.get('/bg', { background: true });
    await flush();
    expect(out()).toEqual(['/draft', '/bg']);
  });

  it('a write waits for nothing', async () => {
    void api.get('/page');
    for (const n of [1, 2, 3]) void api.post(`/write${n}`, {});
    await flush();
    expect(out().sort()).toEqual(['/page', '/write1', '/write2', '/write3']);
  });

  it('a poll is the page\'s own read on its page, also one that was waiting when it was opened', async () => {
    const mine = { background: ['swarm-out'] };
    void api.get('/page');
    void api.get('/runs', mine);
    await pass(500);
    expect(out()).toEqual(['/page']);
    showPage('swarm-out');
    await flush();
    void api.get('/fleet', mine);
    await flush();
    expect(out()).toEqual(['/page', '/runs', '/fleet']);
    expect(readsNow()).toMatchObject({ background: 0, waiting: 0 });
  });
});

describe('a read whose page was left', () => {
  it('is given up while it waits: never sent, and it holds no place', async () => {
    const left = new AbortController();
    void api.get('/page');
    const waited = api.get('/bg', { background: true, signal: left.signal });
    await flush();
    left.abort();
    await expect(waited).rejects.toSatisfy((e: unknown) => axios.isCancel(e));
    await answer('/page');
    await pass(500);
    expect(out()).toEqual(['/page']);
    expect(readsNow()).toMatchObject({ background: 0, waiting: 0 });
  });

  it('is given up on its way, whatever the service did with it', async () => {
    const left = new AbortController();
    const service = { both: () => Promise.all([api.get('/one'), api.get('/two')]) };
    const read = asking({ signal: left.signal }, service.both);
    await flush();
    left.abort();
    await expect(read).rejects.toSatisfy((e: unknown) => axios.isCancel(e));
    expect(sent.map((s) => s.aborted)).toEqual([true, true]);
    expect(readsNow().page).toEqual([]);
    void api.get('/three');                       // asked by nobody in particular
    await flush();
    expect(sent[2].aborted).toBe(false);
  });
});

describe('reading ahead', () => {
  it('waits in the background, each read with a place of its own', async () => {
    void api.get('/shown');
    await flush();
    void readAhead(() => Promise.all([api.get('/a'), api.get('/b'), api.get('/c')]));
    await pass(500);
    expect(out()).toEqual(['/shown']);
    await answer('/shown');
    await pass(200);
    expect(out().slice(1)).toEqual(['/a', '/b']);
    expect(readsNow()).toMatchObject({ page: [], background: 2, waiting: 1 });
  });

  it('two that wait for one read that is asked again later never stop the background for good', async () => {
    // a query both joined, whose first try failed: what asks again is neither of them
    let again = () => undefined as void;
    const tried = api.get('/attention', { background: true }).catch(() => new Promise((ok) => {
      again = () => { void api.get('/attention', { background: true }).then(ok); };
    }));
    void readAhead(() => tried);
    void readAhead(() => tried);
    await flush();
    sent[0].fail();
    await flush();
    again();
    void api.get('/runs', { background: true });
    await pass(200);
    expect(out()).toEqual(['/attention', '/attention', '/runs']);
  });

  it('for a page that is opened while it waits: at once, as that page\'s own read', async () => {
    for (const n of [1, 2]) void api.get(`/bg${n}`, { background: true });
    await flush();
    void readAhead(() => api.get('/roster'), ['bots']);
    void readAhead(() => api.get('/history'), ['history']);
    await pass(500);
    expect(out()).toEqual(['/bg1', '/bg2']);
    showPage('bots');
    await flush();
    expect(out()).toEqual(['/bg1', '/bg2', '/roster']);
    expect(readsNow()).toMatchObject({ page: [{ name: 'GET /roster' }], background: 2, waiting: 1 });
  });
});

it('a given up read asks for no turn', async () => {
  const left = new AbortController();
  left.abort();
  (await enter('GET /x', { signal: left.signal }))();
  expect(readsNow()).toEqual({ page: [], slow: 0, background: 0, waiting: 0 });
});

it('the log names a read without what it was about', () => {
  expect(readName('/inbox/items/itm_12ab/draft')).toBe('/inbox/items/:id/draft');
  expect(readName('/ddd/brain/search?q=secret words')).toBe('/ddd/brain/search');
  expect(readName('/ddd/brains/AcmeMerger/knowledge')).toBe('/ddd/brains/:id/knowledge');
  expect(readName('/ddd/brains/payments/eval')).toBe('/ddd/brains/:id/eval');
});
