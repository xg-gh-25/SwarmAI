/**
 * The person's caller key in the webview: kept in memory, sent only on writes to the daemon.
 *
 * Questions these tests answer:
 *  - is the key fetched from the shell over IPC (refresh only when asked), and fetched again
 *    when the shell says it re-claimed it after a daemon restart?
 *  - does a raw fetch / an axios call carry X-Swarm-Caller-Key on POST/PUT/PATCH/DELETE to
 *    the daemon's own origin, and never on a GET or to another origin?
 *  - with no key (a refused claim, a Hive in a browser) does nothing change?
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
