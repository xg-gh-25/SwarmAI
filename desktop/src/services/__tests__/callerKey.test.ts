/**
 * The person's caller key in the webview: kept in memory, sent only on writes to the daemon.
 *
 * Questions these tests answer:
 *  - is the key fetched from the shell over IPC (refresh only when asked), and fetched again
 *    when the shell says it re-claimed it after a daemon restart?
 *  - does a raw fetch / an axios call carry X-Swarm-Caller-Key on POST/PUT/PATCH/DELETE to
 *    the daemon's own origin, and never on a GET or to another origin?
 *  - with no key (a refused claim, a Hive in a browser) does nothing change?
 *  - is a write the daemon refused for want of a valid key (401) sent again exactly once
 *    with a freshly claimed key, and never a GET, a route's own 401 or a streamed body?
 */
import { describe, it, expect, vi, beforeAll, beforeEach, afterEach } from 'vitest';

const invokeMock = vi.fn();
const listeners: Record<string, () => void> = {};

vi.mock('@tauri-apps/api/core', () => ({ invoke: (...a: unknown[]) => invokeMock(...a) }));
vi.mock('@tauri-apps/api/event', () => ({
  listen: vi.fn(async (event: string, cb: () => void) => {
    listeners[event] = cb;
    return () => {};
  }),
}));
let desktop = true;
vi.mock('../tauri', () => ({
  isDesktop: () => desktop,
  getApiBaseUrl: () => (desktop ? 'http://localhost:18321' : ''),
}));

// test-setup imports the real ../tauri and @tauri-apps modules first; a fresh module
// registry makes this file's mocks apply to callerKey and api.
type CallerKeyModule = typeof import('../callerKey');
let mod: CallerKeyModule;
let CALLER_KEY_HEADER: string;

beforeAll(async () => {
  vi.resetModules();
  mod = await import('../callerKey');
  CALLER_KEY_HEADER = mod.CALLER_KEY_HEADER;
});

describe('callerKey', () => {
  beforeEach(() => {
    desktop = true;
    invokeMock.mockReset();
    mod._setCallerKeyForTest(null);
  });
  afterEach(() => {
    mod._setCallerKeyForTest(null);
  });

  it('fetches the key from the shell, refreshing only when asked', async () => {
    invokeMock.mockResolvedValueOnce('k-1');
    await mod.refreshCallerKey();
    expect(invokeMock).toHaveBeenLastCalledWith('get_caller_key', { refresh: false });
    expect(mod.callerKeyHeader('POST', 'http://localhost:18321/api/x')).toEqual({ [CALLER_KEY_HEADER]: 'k-1' });
    invokeMock.mockResolvedValueOnce('k-2');
    await mod.refreshCallerKey(true);
    expect(invokeMock).toHaveBeenLastCalledWith('get_caller_key', { refresh: true });
    expect(mod.callerKeyHeader('DELETE', 'http://127.0.0.1:18321/api/x')).toEqual({ [CALLER_KEY_HEADER]: 'k-2' });
  });

  it('a refused claim or a failing IPC leaves no key', async () => {
    invokeMock.mockResolvedValueOnce(null);
    await mod.refreshCallerKey();
    expect(mod.callerKeyHeader('POST', 'http://localhost:18321/api/x')).toEqual({});
    invokeMock.mockRejectedValueOnce(new Error('the caller key is for the main window only'));
    await mod.refreshCallerKey();
    expect(mod.callerKeyHeader('POST', 'http://localhost:18321/api/x')).toEqual({});
  });

  it('off the desktop (Hive in a browser) there is no key and no IPC', async () => {
    desktop = false;
    await mod.refreshCallerKey(true);
    expect(invokeMock).not.toHaveBeenCalled();
    mod._setCallerKeyForTest('k');
    expect(mod.callerKeyHeader('POST', '/api/x')).toEqual({});
  });

  it('only writes to the daemon carry the key', () => {
    mod._setCallerKeyForTest('k-3');
    for (const m of ['POST', 'put', 'PATCH', 'DELETE']) {
      expect(mod.callerKeyHeader(m, 'http://localhost:18321/api/a')).toEqual({ [CALLER_KEY_HEADER]: 'k-3' });
    }
    for (const m of ['GET', 'HEAD', 'OPTIONS', undefined]) {
      expect(mod.callerKeyHeader(m, 'http://localhost:18321/api/a')).toEqual({});
    }
    expect(mod.isDaemonUrl('http://localhost:18321/api/a')).toBe(true);
    expect(mod.isDaemonUrl('http://localhost:1420/api/a')).toBe(false); // the Vite page
    expect(mod.isDaemonUrl('https://example.com/api/a')).toBe(false);
    expect(mod.isDaemonUrl('http://evil.localhost.example:18321/api')).toBe(false);
    expect(mod.callerKeyHeader('POST', 'https://example.com/upload')).toEqual({});
  });

  it('wraps fetch: header on a daemon write, untouched otherwise', async () => {
    const seen: Array<{ url: string; headers: Headers }> = [];
    const inner = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
      seen.push({ url, headers: new Headers(init?.headers ?? (input instanceof Request ? input.headers : undefined)) });
      return new Response('{}');
    });
    window.fetch = inner as unknown as typeof window.fetch;
    mod.installCallerKeyFetch();
    mod._setCallerKeyForTest('k-4');
    await window.fetch('http://localhost:18321/api/w', { method: 'POST', headers: { 'Content-Type': 'application/json' } });
    await window.fetch('http://localhost:18321/api/r');
    await window.fetch('https://example.com/api/w', { method: 'POST' });
    await window.fetch(new Request('http://localhost:18321/api/q', { method: 'PUT', headers: { A: '1' } }));
    expect(seen[0].headers.get(CALLER_KEY_HEADER)).toBe('k-4');
    expect(seen[0].headers.get('Content-Type')).toBe('application/json');
    expect(seen[1].headers.get(CALLER_KEY_HEADER)).toBeNull();
    expect(seen[2].headers.get(CALLER_KEY_HEADER)).toBeNull();
    expect(seen[3].headers.get(CALLER_KEY_HEADER)).toBe('k-4');
    expect(seen[3].headers.get('A')).toBe('1');
    // the key is never in a URL
    expect(seen.every((s) => !s.url.includes('k-4'))).toBe(true);
  });

  it('the axios instance adds the key on writes only', async () => {
    const { default: api } = await import('../api');
    const sent: Array<{ method?: string; headers: Record<string, unknown> }> = [];
    api.defaults.adapter = async (config) => {
      sent.push({ method: config.method, headers: { ...(config.headers as Record<string, unknown>) } });
      return { data: {}, status: 200, statusText: 'OK', headers: {}, config };
    };
    mod._setCallerKeyForTest('k-5');
    await api.post('/items', {});
    await api.get('/items');
    expect(sent[0].headers[CALLER_KEY_HEADER]).toBe('k-5');
    expect(sent[1].headers[CALLER_KEY_HEADER]).toBeUndefined();
  });

  describe('a write refused for want of a valid key', () => {
    const REFUSAL = { detail: 'This request changes something and carries no caller credential (X-Swarm-Caller-Key).' };
    type Sent = { method?: string; url?: string; key: unknown };

    async function axiosWith(answer: (n: number, config: { method?: string }) => number) {
      const { default: api } = await import('../api');
      const { AxiosError } = await import('axios');
      const sent: Sent[] = [];
      api.defaults.adapter = async (config) => {
        sent.push({ method: config.method, url: config.url, key: (config.headers as Record<string, unknown>)[CALLER_KEY_HEADER] });
        const status = answer(sent.length, config);
        const response = { data: status === 401 ? REFUSAL : { ok: true }, status, statusText: '', headers: {}, config };
        if (status >= 400) throw new AxiosError('refused', 'ERR_BAD_REQUEST', config, null, response);
        return response;
      };
      return { api, sent };
    }

    it('retries a write once with a refreshed key after a 401', async () => {
      const { api, sent } = await axiosWith((n) => (n === 1 ? 401 : 200));
      mod._setCallerKeyForTest('k-old');
      invokeMock.mockResolvedValueOnce('k-new');
      const r = await api.post('/items', { a: 1 });
      expect(r.data).toEqual({ ok: true });
      expect(invokeMock).toHaveBeenCalledTimes(1);
      expect(invokeMock).toHaveBeenCalledWith('get_caller_key', { refresh: true });
      expect(sent.map((s) => s.key)).toEqual(['k-old', 'k-new']);
      expect(sent.map((s) => s.url)).toEqual(['/items', '/items']);
    });

    it('a write sent before the key arrived is retried with the key', async () => {
      const { api, sent } = await axiosWith((n) => (n === 1 ? 401 : 200));
      invokeMock.mockResolvedValueOnce('k-first');
      await api.delete('/items/1');
      expect(sent.map((s) => s.key)).toEqual([undefined, 'k-first']);
    });

    it('does not retry a write twice', async () => {
      const { api, sent } = await axiosWith(() => 401);
      mod._setCallerKeyForTest('k-a');
      invokeMock.mockResolvedValueOnce('k-b').mockResolvedValueOnce('k-c');
      await expect(api.put('/items/1', {})).rejects.toMatchObject({ statusCode: 401 });
      expect(sent).toHaveLength(2);
      expect(invokeMock).toHaveBeenCalledTimes(1);
    });

    it('a GET is not retried and does not get the key', async () => {
      const { api, sent } = await axiosWith(() => 401);
      mod._setCallerKeyForTest('k-g');
      await expect(api.get('/items')).rejects.toMatchObject({ statusCode: 401 });
      expect(sent).toEqual([{ method: 'get', url: '/items', key: undefined }]);
      expect(invokeMock).not.toHaveBeenCalled();
    });

    it('a read only the person may make is sent again once with a fresh key', async () => {
      const { api, sent } = await axiosWith((n) => (n === 1 ? 403 : 200));
      mod._setCallerKeyForTest('k-old');
      invokeMock.mockResolvedValueOnce('k-new');
      await api.get('/social/x', { callerKeyOnRead: true });
      expect(sent.map((x) => x.key)).toEqual(['k-old', 'k-new']);
      const plain = await axiosWith(() => 403);
      await expect(plain.api.get('/other')).rejects.toMatchObject({ statusCode: 403 });
      expect(plain.sent).toHaveLength(1);
    });

    it('a file read by its whole path carries the key, whichever view asks; a workspace path does not', async () => {
      const { api, sent } = await axiosWith(() => 200);
      mod._setCallerKeyForTest('k-p');
      const read = async (url: string, path: string) => {
        await api.get(url, { params: { path } });
        return sent.at(-1)!.key;
      };
      for (const url of ['/workspace/file', '/workspace/file/raw', '/workspace/file/preview', '/workspace/file/meta',
        '/workspace/file/committed', '/workspace/content-url']) {
        for (const path of ['/Volumes/work/a.md', '~/a.md', 'D:\\a.md', 'D:/a.md', '\\\\nas\\a.md']) expect(await read(url, path)).toBe('k-p');
        expect(await read(url, 'Knowledge/a.md')).toBeUndefined();
      }
      // it only looks a name up, and other routes' paths are not files to show
      expect(await read('/workspace/file/resolve', '/tmp/a.md')).toBeUndefined();
      expect(await read('/workspace/tree', '/tmp/a.md')).toBeUndefined();
    });

    it('a file read refused for an old key is asked again once with a fresh one; with a good key it is not', async () => {
      const first = await axiosWith((n) => (n === 1 ? 400 : 200));
      mod._setCallerKeyForTest('k-old');
      invokeMock.mockResolvedValueOnce('k-new');
      await first.api.get('/workspace/file/meta', { params: { path: '/tmp/a.png' } });
      expect(first.sent.map((s) => s.key)).toEqual(['k-old', 'k-new']);

      const good = await axiosWith(() => 400);
      invokeMock.mockResolvedValueOnce('k-new');
      await expect(good.api.get('/workspace/file', { params: { path: '/dev/null' } })).rejects.toMatchObject({ statusCode: 400 });
      expect(good.sent).toHaveLength(1);
      invokeMock.mockClear();
      await expect(good.api.get('/workspace/file', { params: { path: 'a/../../b' } })).rejects.toMatchObject({ statusCode: 400 });
      expect(invokeMock).not.toHaveBeenCalled();
    });

    it("a route's own 401 (not the key refusal) is not retried", async () => {
      const { default: api } = await import('../api');
      const { AxiosError } = await import('axios');
      let calls = 0;
      api.defaults.adapter = async (config) => {
        calls++;
        const response = { data: { detail: 'needs_login' }, status: 401, statusText: '', headers: {}, config };
        throw new AxiosError('refused', 'ERR_BAD_REQUEST', config, null, response);
      };
      mod._setCallerKeyForTest('k-r');
      await expect(api.post('/aws-account/verify', null)).rejects.toMatchObject({ statusCode: 401 });
      expect(calls).toBe(1);
      expect(invokeMock).not.toHaveBeenCalled();
    });

    function fetchWith(answer: (n: number) => number) {
      const seen: Array<{ method: string; key: string | null; body: unknown }> = [];
      window.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
        const isReq = input instanceof Request;
        seen.push({
          method: init?.method ?? (isReq ? (input as Request).method : 'GET'),
          key: new Headers(init?.headers ?? (isReq ? (input as Request).headers : undefined)).get(CALLER_KEY_HEADER),
          body: init?.body,
        });
        const status = answer(seen.length);
        return new Response(JSON.stringify(status === 401 ? REFUSAL : {}), { status });
      }) as typeof window.fetch;
      mod._resetFetchForTest();
      mod.installCallerKeyFetch();
      return seen;
    }

    it('a raw fetch write is retried once with a refreshed key', async () => {
      const seen = fetchWith((n) => (n === 1 ? 401 : 200));
      mod._setCallerKeyForTest('k-f1');
      invokeMock.mockResolvedValueOnce('k-f2');
      const r = await window.fetch('http://localhost:18321/api/w', { method: 'POST', body: '{"a":1}' });
      expect(r.status).toBe(200);
      expect(seen.map((s) => [s.key, s.body])).toEqual([['k-f1', '{"a":1}'], ['k-f2', '{"a":1}']]);
    });

    it('a raw fetch write is not retried twice, nor with a streamed body, nor a GET', async () => {
      let seen = fetchWith(() => 401);
      mod._setCallerKeyForTest('k-s1');
      invokeMock.mockResolvedValue('k-s2');
      expect((await window.fetch('http://localhost:18321/api/w', { method: 'POST' })).status).toBe(401);
      expect(seen).toHaveLength(2);

      seen = fetchWith(() => 401);
      mod._setCallerKeyForTest('k-s3');
      const stream = new ReadableStream({ start(c) { c.close(); } });
      expect((await window.fetch('http://localhost:18321/api/w', { method: 'POST', body: stream })).status).toBe(401);
      expect(seen).toHaveLength(1);

      seen = fetchWith(() => 401);
      mod._setCallerKeyForTest('k-s4');
      invokeMock.mockClear();
      expect((await window.fetch('http://localhost:18321/api/r')).status).toBe(401);
      expect(seen).toEqual([{ method: 'GET', key: null, body: undefined }]);
      expect(invokeMock).not.toHaveBeenCalled();
    });
  });

  it('fetches the key again when the shell re-claimed it', async () => {
    invokeMock.mockResolvedValue('k-6');
    await mod.initCallerKey();
    expect(listeners['caller-key-changed']).toBeTypeOf('function');
    invokeMock.mockResolvedValue('k-7');
    listeners['caller-key-changed']();
    await new Promise((r) => setTimeout(r, 0));
    expect(mod.callerKeyHeader('POST', 'http://localhost:18321/api/x')).toEqual({ [CALLER_KEY_HEADER]: 'k-7' });
  });
});
