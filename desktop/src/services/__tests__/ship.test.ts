/**
 * services/ship: the ship loop's routes from the desktop.
 *
 * Questions these tests answer:
 *  - caller key: do the two status reads (which answer only the person or an agent) carry
 *    the person's caller key, while every other GET still carries none?
 *  - do the person-only writes send the contract's bodies (grant, ci-command with null for
 *    empty, the delivery cleared with method default), and is there no call for confirming
 *    push rules nor one setting delivery commands?
 *  - is a daemon without part E4 (no ci_command, no scanners) read as "not there", not as
 *    "no command" or "scanners missing"? Is a delivery shape this client does not know read
 *    as not valid, never as git push?
 */
import { describe, it, expect, vi, beforeAll, afterEach } from 'vitest';
import { AxiosError } from 'axios';

vi.mock('@tauri-apps/api/core', () => ({ invoke: vi.fn() }));
vi.mock('@tauri-apps/api/event', () => ({ listen: vi.fn(async () => () => {}) }));
vi.mock('../tauri', () => ({ isDesktop: () => true, getApiBaseUrl: () => 'http://localhost:18321' }));

/** an answer the fake daemon refuses with, FastAPI style: ``{detail}`` and a status */
class Refusal { constructor(readonly status: number, readonly detail: string) {} }
type Sent = { method?: string; url?: string; params?: unknown; data?: unknown; key: unknown };
let sent: Sent[] = [];
let answer: (url: string) => unknown = () => ({});
let caller: typeof import('../callerKey');
let ship: typeof import('../ship');

beforeAll(async () => {
  vi.resetModules();
  caller = await import('../callerKey');
  const { default: api } = await import('../api');
  ship = await import('../ship');
  api.defaults.adapter = async (config) => {
    const headers = config.headers as Record<string, unknown>;
    sent.push({ method: config.method, url: config.url, params: config.params,
      data: typeof config.data === 'string' ? JSON.parse(config.data) : config.data,
      key: headers[caller.CALLER_KEY_HEADER] });
    const data = answer(config.url ?? '');
    if (data instanceof Refusal) {
      const response = { data: { detail: data.detail }, status: data.status, statusText: '', headers: {}, config };
      throw new AxiosError('refused', 'ERR_BAD_REQUEST', config, null, response);
    }
    return { data, status: 200, statusText: 'OK', headers: {}, config };
  };
});

afterEach(() => { sent = []; answer = () => ({}); caller._setCallerKeyForTest(null); });

describe('caller key', () => {
  it('the two status reads carry it; any other GET does not', async () => {
    caller._setCallerKeyForTest('k-ship');
    const { default: api } = await import('../api');
    answer = (url) => (url === '/ship/status' ? { repo: '/r', branch: 'main', ship: 'off', last_pass: null, unshipped: [] } : { repos: [] });
    await ship.shipService.status('/r');
    await ship.shipService.ciStatus();
    await api.get('/attention');
    expect(sent.map((s) => [s.url, s.key])).toEqual([
      ['/ship/status', 'k-ship'], ['/swarm-out/ship/status', 'k-ship'], ['/attention', undefined],
    ]);
    expect(sent[0].params).toEqual({ repo: '/r' });
  });

  it('without a key (a Hive in a browser) the reads carry none', async () => {
    answer = () => ({ repos: [] });
    await ship.shipService.ciStatus('/r');
    expect(sent[0].key).toBeUndefined();
    expect(sent[0].params).toEqual({ repo: '/r' });
  });
});

describe('writes', () => {
  it('send the contract bodies, with the key', async () => {
    caller._setCallerKeyForTest('k-w');
    answer = (url) => (url === '/ship/grant' ? { repo: '/r', branch: 'main', ship: 'auto' } : {});
    expect(await ship.shipService.setGrant('/r', 'auto')).toBe('auto');
    await ship.shipService.setCiCommand('/r', null);
    await ship.shipService.setCiCommand('/r', 'scripts/ci.sh');
    expect(sent.map((s) => [s.method, s.url, s.data, s.key])).toEqual([
      ['put', '/ship/grant', { repo: '/r', ship: 'auto' }, 'k-w'],
      ['put', '/ship/ci-command', { repo: '/r', command: null }, 'k-w'],
      ['put', '/ship/ci-command', { repo: '/r', command: 'scripts/ci.sh' }, 'k-w'],
    ]);
    // the delivery's only client write clears the person's setting: an internal repository
    // takes its delivery from the toolkit
    await ship.shipService.clearDelivery('/r');
    expect(sent.at(-1)).toMatchObject({ method: 'put', url: '/ship/delivery', data: { repo: '/r', method: 'default' }, key: 'k-w' });
    expect(Object.keys(ship.shipService).sort()).toEqual(['ciStatus', 'clearDelivery', 'setCiCommand', 'setGrant', 'status']);
  });
});

describe('refusals', () => {
  it.each([400, 403])('a %i refusal of a grant reaches the caller with the route\'s detail as its message', async (code) => {
    answer = () => new Refusal(code, 'granting automatic pushes is the person\'s decision (asked by: agent)');
    const err = await ship.shipService.setGrant('/r', 'auto').catch((e: unknown) => e);
    const { extractErrorResponse } = await import('../api');
    expect(extractErrorResponse(err).message).toBe('granting automatic pushes is the person\'s decision (asked by: agent)');
  });
});

describe('status shape', () => {
  it('an older daemon: no ci_command and no scanners fields', async () => {
    answer = () => ({ repo: '/r', branch: 'main', ship: 'auto', last_pass: null, unshipped: [] });
    const s = await ship.shipService.status('/r');
    expect('ci_command' in s).toBe(false);
    expect(s.scanners).toBeUndefined();
    expect('delivery' in s).toBe(false);
    expect('grant_source' in s).toBe(false);
  });

  it('the grant source as the route sends it; an unknown one is left out', async () => {
    const base = { repo: '/r', branch: 'main', ship: 'auto', last_pass: null, unshipped: [] };
    answer = () => ({ ...base, grant_source: 'toolkit' });
    expect((await ship.shipService.status('/r')).grant_source).toBe('toolkit');
    answer = () => ({ ...base, grant_source: 'elsewhere' });
    expect('grant_source' in (await ship.shipService.status('/r'))).toBe(false);
  });

  it('delivery: each method as the route sends it; an unknown shape is not valid', async () => {
    const base = { repo: '/r', branch: 'main', ship: 'off', last_pass: null, unshipped: [] };
    const read = async (delivery: unknown) => { answer = () => ({ ...base, delivery }); return (await ship.shipService.status('/r')).delivery; };
    expect(await read({ method: 'push' })).toEqual({ method: 'push' });
    expect(await read({ method: 'command', deliver_command: 'd', readback_command: 'r' }))
      .toEqual({ method: 'command', deliver_command: 'd', readback_command: 'r' });
    expect(await read({ method: 'command', deliver_command: 'd', readback_command: 'r', source: 'toolkit' }))
      .toEqual({ method: 'command', deliver_command: 'd', readback_command: 'r', source: 'toolkit' });
    expect(await read({ method: 'invalid', why: 'bad' })).toEqual({ method: 'invalid', why: 'bad' });
    expect(await read({ method: 'command', deliver_command: 'd' })).toEqual({ method: 'invalid', why: '' });
    expect(await read(null)).toEqual({ method: 'invalid', why: '' });
  });

  it('part E4: the stored command and the scanners', async () => {
    answer = () => ({ repo: '/r', branch: 'main', ship: 'off', last_pass: null, unshipped: [],
      ci_command: null, scanners: { ok: false, missing: ['gitleaks'] } });
    const s = await ship.shipService.status('/r');
    expect(s.ci_command).toBeNull();
    expect(s.scanners).toEqual({ ok: false, missing: ['gitleaks'] });
  });
});
