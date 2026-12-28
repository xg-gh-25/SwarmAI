/** The connections that stay open (services/streams, sessionEvents, chat).
 *
 *  Questions: with six chats at work and the event stream, how many streams share the name the
 *  reads use (the web view allows six connections to one name); is the other name used only once
 *  it was seen to answer; is a stream's place given back however it ends; does the site's own
 *  address have no other name? */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { _resetStreams, APART_MAX, findOtherName, holdStream, otherName, streamsNow } from '../streams';
import { chatService } from '../chat';
import { createSessionEventsClient } from '../sessionEvents';

const LIMIT = 6;
/** Every request, with what ends its stream. */
let asked: Array<{ url: string; end: () => void }>;
let health: () => Promise<Response>;
beforeEach(() => {
  _resetStreams();
  vi.stubEnv('VITE_API_URL', 'http://localhost:18321');
  asked = [];
  health = async () => new Response('{}');
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith('/health')) return health();
    let end = () => undefined as void;
    const body = new ReadableStream<Uint8Array>({ start(c) {
      end = () => { c.enqueue(new TextEncoder().encode('data: [DONE]\n\n')); c.close(); };
      init?.signal?.addEventListener('abort', () => c.error(new DOMException('gone', 'AbortError')));
    } });
    asked.push({ url, end: () => end() });
    return new Response(body);
  }));
});
afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); });
const chat = (n: number) => chatService.streamChat({ agentId: 'a', sessionId: `s${n}`, message: 'hi' } as never, () => undefined, () => undefined, () => undefined, () => undefined);
const onReads = () => asked.filter((a) => a.url.startsWith('http://localhost:')).length;

it('six chats at work and the event stream leave the reads at least three connections', async () => {
  await findOtherName();
  const events = createSessionEventsClient();
  events.start();
  const stops = [1, 2, 3, 4, 5, 6].map(chat);
  await vi.waitFor(() => expect(asked).toHaveLength(7));
  expect(LIMIT - onReads()).toBeGreaterThanOrEqual(3);
  expect(asked.length - onReads()).toBeLessThan(LIMIT);            // and none waits on the other name
  expect(streamsNow()).toEqual({ apart: APART_MAX, beside: 2 });
  stops.forEach((stop) => stop());
  events.stop();
  await vi.waitFor(() => expect(streamsNow()).toEqual({ apart: 0, beside: 0 }));
});

it('a chat that is answered gives its place to the next', async () => {
  await findOtherName();
  for (const n of [1, 2, 3, 4, 5]) chat(n);
  await vi.waitFor(() => expect(asked).toHaveLength(5));
  asked[0].end();
  await vi.waitFor(() => expect(streamsNow().apart).toBe(4));
  chat(6);
  await vi.waitFor(() => expect(asked).toHaveLength(6));
  expect(onReads()).toBe(0);
});

it.each([['does not answer', async () => { throw new TypeError('refused'); }], ['is another service', async () => new Response('', { status: 421 })]])(
  'an other name that %s is not used', async (_what, says) => {
    health = says as () => Promise<Response>;
    expect(await findOtherName()).toBe(false);
    chat(1);
    await vi.waitFor(() => expect(asked).toHaveLength(1));
    expect(asked[0].url).toMatch(/^http:\/\/localhost:18321\/api\/chat\/stream/);
  });

it('is asked again until it answers: a backend busy at the start is no reason to do without it', async () => {
  vi.useFakeTimers();
  let up = false;
  health = async () => { if (!up) throw new TypeError('busy'); return new Response('{}'); };
  expect(await findOtherName()).toBe(false);
  up = true;
  await vi.advanceTimersByTimeAsync(2100);
  expect(holdStream().base).toBe('http://127.0.0.1:18321');
  vi.useRealTimers();
});

it('is given up once a stream could not reach it', async () => {
  await findOtherName();
  health = async () => { throw new TypeError('gone'); };
  const answered = globalThis.fetch;
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    if (url.includes('/api/chat/stream') && url.startsWith('http://127.0.0.1')) throw new TypeError('refused');
    return answered(url, init);
  }));
  chat(1);
  await vi.waitFor(() => expect(streamsNow()).toEqual({ apart: 0, beside: 0 }));
  chat(2);
  await vi.waitFor(() => expect(asked).toHaveLength(1));
  expect(asked[0].url).toMatch(/^http:\/\/localhost:/);
});

it('a backend that came back on another port is asked again first', async () => {
  await findOtherName();
  vi.stubEnv('VITE_API_URL', 'http://localhost:19000');
  expect(holdStream().base).toBe('http://localhost:19000');
  await findOtherName();
  expect(holdStream().base).toBe('http://127.0.0.1:19000');
});

describe('otherName', () => {
  it.each([['http://localhost:1', 'http://127.0.0.1:1'], ['http://127.0.0.1:1', 'http://localhost:1'], ['', null],
    ['https://hive.example.com', null], ['http://192.168.1.4:80', null]])('%s -> %s', (from, to) => { expect(otherName(from)).toBe(to); });
});
