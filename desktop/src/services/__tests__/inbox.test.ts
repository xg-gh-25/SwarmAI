/**
 * inbox client — the desktop mirror of backend/schemas/inbox.py.
 *
 * Invariants:
 *   - every route the schema's docstring lists has a client method that calls it
 *     (read from the real schema file, so a route added there fails here until the
 *     client has it);
 *   - `send` posts exactly once and returns a 403/409 as a refusal value with the
 *     server's reason code, message and redacted spans; a 5xx or network error is
 *     thrown, never retried;
 *   - `markShown` posts the draft id and the sha256 of the UTF-8 text, as Python hashes it;
 *   - counts read from a backend without the route (an empty / foreign body) are zeros.
 *
 * The HTTP boundary (services/api) is mocked.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const calls: Array<{ method: string; url: string; body?: unknown; config?: unknown }> = [];
const respond = vi.fn<(method: string, url: string) => unknown>(() => ({ data: {}, status: 200 }));
vi.mock('../api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../api')>();
  const rec = (method: string) => vi.fn(async (url: string, body?: unknown, config?: unknown) => {
    calls.push({ method, url, body, config });
    const r = respond(method, url);
    if (r instanceof Error) throw r;
    return r;
  });
  return { ...actual, default: { get: rec('GET'), post: rec('POST'), put: rec('PUT'), patch: rec('PATCH'), delete: rec('DELETE') } };
});

import { inboxService, parseSendRefusal, channelKey, textSha } from '../inbox';
import { inboxAutoService } from '../../botPlugins/inbox/auto';
import { groupsService } from '../../botPlugins/inbox/queries';
import { feedsService } from '../../botPlugins/signals/feeds';

beforeEach(() => { calls.length = 0; respond.mockReset(); respond.mockImplementation(() => ({ data: {}, status: 200 })); });

/** Routes from the docstrings of the schema and of what the Bots that have some add: "GET  /api/inbox/x",
 *  "GET/POST /api/inbox/feeds". */
function schemaRoutes(): Array<{ method: string; path: string }> {
  const doc = [readFileSync(join(__dirname, '../../../../backend/schemas/inbox.py'), 'utf8'),
    readFileSync(join(__dirname, '../../../../backend/bot_plugins/signals/routes.py'), 'utf8'),
    readFileSync(join(__dirname, '../../../../backend/bot_plugins/inbox/schemas.py'), 'utf8')]
    .map((src) => src.slice(0, src.indexOf('"""', 3))).join('\n');
  const out: Array<{ method: string; path: string }> = [];
  for (const m of doc.matchAll(/((?:GET|POST|PUT|PATCH|DELETE)(?:\/(?:GET|POST|PUT|PATCH|DELETE))*)\s+`*(\/api\/inbox[^\s`?,]*)/g)) {
    for (const method of m[1].split('/')) out.push({ method, path: m[2] });
  }
  return out;
}

const asRegex = (path: string) =>
  new RegExp(`^${path.replace(/^\/api/, '').replace(/\{[^}]+\}/g, '[^/?]+').replace(/\//g, '\\/')}(\\?.*)?$`);

describe('inbox client: the schema is covered', () => {
  it('every route in the schema has a client method', async () => {
    const routes = schemaRoutes();
    expect(routes.length).toBeGreaterThan(20); // the scan really reads the docstring
    expect(routes).toContainEqual({ method: 'PATCH', path: '/api/inbox/sources/{id}' });
    expect(routes).toContainEqual({ method: 'DELETE', path: '/api/inbox/feeds/{id}/members' });
    expect(routes).toContainEqual({ method: 'POST', path: '/api/inbox/auto/{id}/stop' });
    expect(routes).toContainEqual({ method: 'GET', path: '/api/inbox/groups' });
    respond.mockImplementation(() => ({ data: {}, status: 200 }));
    await inboxService.counts('inbox');
    for (const lane of ['reply', 'proposed', 'aware', 'trend'] as const) await inboxService.items(lane);
    await inboxService.answered('inbox');
    await groupsService.list('inbox');
    await inboxAutoService.get();
    await inboxAutoService.save({ mode: 'off' });
    await inboxAutoService.heldBack();
    await inboxAutoService.stop('a1');
    await inboxAutoService.now('a1');
    await inboxAutoService.mark('a1', 'right');
    await inboxAutoService.writer('a1', 'colleague');
    await inboxAutoService.takeBack('a1');
    await inboxService.quietItems('aware', 'inbox');
    await inboxService.item('i1');
    await inboxService.target('i1');
    await inboxService.draft('i1');
    await inboxService.redraft('i1');
    await inboxService.markShown('i1', 'd1', 'hi');
    await inboxService.send('i1', { draft_id: 'd1', text: 'hi', target_sha: 'sha' });
    await inboxService.action('i1', 'later');
    await inboxService.action('i1', 'later', 'tomorrow');
    await inboxService.actMany(['i1'], 'done');
    await inboxService.sends('all');
    await inboxService.notSent('s1');
    await inboxService.resend('s1');
    await inboxService.trendSummary();
    await inboxService.sources();
    await inboxService.retrySource('slack');
    await inboxService.availableSources();
    await inboxService.addSource({ kind: 'slack', backend: 'slack-web', secrets: { user_token: 't' } });
    await inboxService.updateSource('slack-1', { enabled: false });
    await inboxService.removeSource('slack-1');
    await inboxService.setSourceSecret('slack-1', 'user_token', 't');
    await inboxService.refresh();
    await feedsService.list();
    await feedsService.add({ id: 'f', name: 'F', type: 'rss' });
    await feedsService.update('f', { enabled: false });
    await feedsService.remove('f');
    await feedsService.addMember('f', 'https://a/b');
    await feedsService.removeMember('f', 'https://a/b');
    const missing = routes.filter((r) => !calls.some((c) => c.method === r.method && asRegex(r.path).test(c.url)));
    expect(missing).toEqual([]);
    // the client never adds a second /api (the axios instance prepends it)
    expect(calls.filter((c) => c.url.startsWith('/api/'))).toEqual([]);
  });

  it('sends the request body the schema names (draft_id, text, target_sha) and the action', async () => {
    await inboxService.send('i 1', { draft_id: null, text: 'hello', target_sha: 'abc' });
    await inboxService.action('i 1', 'dismiss');
    expect(calls[0]).toMatchObject({ method: 'POST', url: '/inbox/items/i%201/send', body: { draft_id: null, text: 'hello', target_sha: 'abc' } });
    expect(calls[1]).toMatchObject({ method: 'POST', url: '/inbox/items/i%201/action', body: { action: 'dismiss' } });
  });
});

describe('inbox client: writes carry no constant app header', () => {
  // who calls is the caller key the api instance adds (services/callerKey.ts), not a header here
  it('no write carries X-Swarm-User-Action', async () => {
    await inboxService.redraft('i1');
    await inboxService.markShown('i1', 'd1', 'x');
    await inboxService.send('i1', { draft_id: null, text: 'x', target_sha: 's' });
    await inboxService.action('i1', 'done');
    await inboxService.notSent('s1');
    await inboxService.resend('s1');
    await inboxService.retrySource('mail');
    await inboxService.refresh();
    await feedsService.add({ id: 'f', name: 'F', type: 'rss' });
    await feedsService.update('f', { enabled: false });
    await feedsService.remove('f');
    await feedsService.addMember('f', 'v');
    await feedsService.removeMember('f', 'v');
    await inboxService.addSource({ kind: 'slack', backend: 'slack-web' });
    await inboxService.updateSource('s', { interval_s: 900 });
    await inboxService.removeSource('s');
    await inboxService.setSourceSecret('s', 'user_token', 'v');
    expect(calls).toHaveLength(17);
    for (const c of calls) {
      const cfg = (c.method === 'DELETE' ? c.body : c.config) as { headers?: Record<string, string> } | undefined;
      expect([c.url, cfg?.headers?.['X-Swarm-User-Action']]).toEqual([c.url, undefined]);
    }
  });
});

describe('inbox client: send', () => {
  it('send returns a refusal for 409 and posts once', async () => {
    respond.mockImplementation(() => ({ status: 409, data: { detail: { code: 'redacted', message: 'Looks like a key', spans: [{ start: 2, end: 5, replacement: '[x]' }, { start: 7, end: 9, replacement: '' }], target: null, reason: '' } } }));
    const r = await inboxService.send('i1', { draft_id: 'd', text: 'x', target_sha: 's' });
    expect(r).toEqual({ ok: false, refusal: { code: 'redacted', message: 'Looks like a key', spans: [{ start: 2, end: 5 }, { start: 7, end: 9 }] } });
    expect(calls.filter((c) => c.url.endsWith('/send'))).toHaveLength(1);
    // 403 / 409 are accepted as answers; anything else still fails the request
    const cfg = calls[0].config as { validateStatus: (s: number) => boolean };
    expect([200, 403, 409].map(cfg.validateStatus)).toEqual([true, true, true]);
    expect([400, 500, 502].map(cfg.validateStatus)).toEqual([false, false, false]);
  });

  it("a refused caller's 403 carries its sentence", async () => {
    // middleware/error_handler.caller_refused_handler: {detail: <sentence>, code}
    respond.mockImplementation(() => ({ status: 403, data: { detail: "sending a message is the person's decision (asked by: agent)", code: 'not_the_person' } }));
    const r = await inboxService.send('i1', { draft_id: null, text: 'x', target_sha: 's' });
    expect(r).toEqual({ ok: false, refusal: { code: 'forbidden', message: "sending a message is the person's decision (asked by: agent)", spans: [] } });
  });

  it('a 403 with a sentence is a forbidden refusal carrying that sentence', async () => {
    respond.mockImplementation(() => ({ status: 403, data: { detail: 'caller is not the desktop UI' } }));
    const r = await inboxService.send('i1', { draft_id: null, text: 'x', target_sha: 's' });
    expect(r).toEqual({ ok: false, refusal: { code: 'forbidden', message: 'caller is not the desktop UI', spans: [] } });
  });

  it('an error is thrown once and never retried', async () => {
    respond.mockImplementation(() => new Error('network down'));
    await expect(inboxService.send('i1', { draft_id: null, text: 'x', target_sha: 's' })).rejects.toThrow('network down');
    expect(calls.filter((c) => c.url.endsWith('/send'))).toHaveLength(1);
  });

  it('reads the SendRefusalOut body of the contract', () => {
    const target = { label: 'x', recipients: ['a@b'], public: false, flags: [], target_sha: 'n', can_send: true };
    expect(parseSendRefusal(409, { detail: { code: 'target_changed', message: 'm', spans: [], target, reason: '' } }))
      .toEqual({ code: 'target_changed', message: 'm', spans: [], target });
    expect(parseSendRefusal(409, { detail: { code: 'not_open', message: 'the item is done', spans: [], target: null, reason: 'x' } }))
      .toEqual({ code: 'not_open', message: 'the item is done', spans: [] });
    expect(parseSendRefusal(409, null).code).toBe('conflict');
    // malformed spans are dropped, not trusted
    expect(parseSendRefusal(409, { detail: { code: 'redacted', spans: [{ start: 5, end: 2 }, { start: 'a', end: 3 }, { start: -1, end: 2 }, [0, 3]] } }).spans).toEqual([]);
  });
});

describe('inbox client: sources', () => {
  it('addSource returns a refusal with the fix as a value, posting once', async () => {
    respond.mockImplementation(() => ({ status: 400, data: { detail: { code: 'whoami_failed', message: 'login expired', fix: 'run mwinit -f' } } }));
    const r = await inboxService.addSource({ kind: 'slack', backend: 'mcp:s', options: { tool_family: 'slack-mcp' } });
    expect(r).toEqual({ ok: false, refusal: { code: 'whoami_failed', message: 'login expired', fix: 'run mwinit -f' } });
    expect(calls).toHaveLength(1);
    const cfg = calls[0].config as { validateStatus: (s: number) => boolean };
    expect([200, 400, 409, 422, 503].map(cfg.validateStatus)).toEqual([true, true, true, true, true]);
    expect([403, 500].map(cfg.validateStatus)).toEqual([false, false]);
  });

  it('a secret goes only in the request body, and sources call their routes', async () => {
    await inboxService.setSourceSecret('s 1', 'user_token', 'xoxp-1');
    await inboxService.updateSource('s 1', { watched_channels: ['#a'] });
    await inboxService.availableSources(true);
    expect(calls[0]).toMatchObject({ method: 'POST', url: '/inbox/sources/s%201/secret', body: { name: 'user_token', value: 'xoxp-1' } });
    expect(calls[1]).toMatchObject({ method: 'PATCH', url: '/inbox/sources/s%201', body: { watched_channels: ['#a'] } });
    expect(calls[2]).toMatchObject({ method: 'POST', url: '/inbox/sources/available?refresh=true' });
    expect(calls.map((c) => c.url).join(' ')).not.toContain('xoxp-1');
  });
});

describe('inbox client: tolerant reads', () => {
  it('counts from a body that is not the schema are zeros', async () => {
    respond.mockImplementation(() => ({ status: 200, data: [] }));
    expect(await inboxService.counts('inbox')).toEqual({ sends_need_you: 0, updated_at: null });
  });

  it('feeds are read from {sources} and mapped to the FeedSource shape', async () => {
    respond.mockImplementation(() => ({ status: 200, data: { sources: [{ id: 'a', name: 'A', type: 'rss', tier: 't', enabled: true, managed_by: 'user', member_kind: 'urls', members: ['u'], member_count: 1 }] } }));
    expect(await feedsService.list()).toEqual([{ id: 'a', name: 'A', type: 'rss', enabled: true, managedBy: 'user', members: ['u'], memberCount: 1, membersTruncated: false, memberKind: 'urls' }]);
  });

  it('channelKey maps every source kind to a channel colour family', () => {
    expect(['slack', 'mail', 'github', 'feed', 'feed:rss', 'jira', ''].map(channelKey)).toEqual(['slack', 'mail', 'github', 'feed', 'feed', 'other', 'other']);
  });
});

describe('inbox client: a draft shown', () => {
  // python3 -c "import hashlib; print(hashlib.sha256('Thursday works — 周四可以'.encode()).hexdigest())"
  const SHA_OF_TEXT = '7ad1aabf151ed76993023172c35b9b42af6f4e1611bab06a32545bbbe7ae77d9';

  it('posts the draft id and the sha256 of the UTF-8 text', async () => {
    await inboxService.markShown('i/1', 'd1', 'Thursday works — 周四可以');
    expect(calls).toHaveLength(1);
    expect(calls[0]).toMatchObject({ method: 'POST', url: '/inbox/items/i%2F1/draft/shown', body: { draft_id: 'd1', text_sha: SHA_OF_TEXT } });
  });

  it('textSha of the empty text is the sha256 of no bytes', async () => {
    expect(await textSha('')).toBe('e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855');
  });
});
