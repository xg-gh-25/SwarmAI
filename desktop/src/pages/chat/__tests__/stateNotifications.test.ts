/**
 * When a change of a chat's task state is told, and in which words
 * (pages/chat/stateNotifications).
 *
 * Questions:
 *  1. which changes are told and which are not;
 *  2. what is no change (the first state seen, `none` in between, what is found after the
 *     backend was away);
 *  3. does the window's focus stop it, at the change and when it would go out;
 *  4. settle and grouping;
 *  5. do the words hold only what a lock screen may show, as plain text.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import en from '../../../i18n/locales/en.json';
import type { Message } from '../../../types';
import {
  createStateNotifier, GROUP_MAX_MS, lastPersonMessage, LONG_WORK_MS, noticeText, SETTLE_MS, type Notice, type WatchedTab,
} from '../stateNotifications';
import type { TaskState } from '../taskState';

const RUNNING: TaskState = { kind: 'running' };
const NONE: TaskState = { kind: 'none' };
const FINISHED: TaskState = { kind: 'finished' };
const LEFT: TaskState = { kind: 'left', items: ['Push the secret branch', 'Run it'] };
const BACKGROUND: TaskState = { kind: 'background', items: [{ type: 'agent', id: 'a', title: 'Review' }] };
const NETWORK: TaskState = { kind: 'waits_network', why: 'network' };
const stopped = (why: 'you' | 'error' | 'crashed' | 'turn_limit' | 'restarted' | 'interrupted'): TaskState =>
  ({ kind: 'stopped_early', why, offerContinue: true });
const asks = (id: string, title = 'Which way?'): TaskState => ({ kind: 'waits_for_you', what: { type: 'question', id, title } });

const t = ((key: string, o: Record<string, unknown> = {}) =>
  key.split('.').reduce<unknown>((n, k) => (n as Record<string, unknown> | undefined)?.[k], en) ?? o.defaultValue) as never;

let now: number;
let focused: boolean;
let on: boolean;
let sent: Notice[][];
let notifier: ReturnType<typeof createStateNotifier>;
let live: number | null;
const kinds = () => sent.map((group) => group.map((n) => n.state.kind));

const START = Date.parse('2026-12-01T12:00:00Z');
const tab = (state: TaskState, over: Partial<WatchedTab> = {}): WatchedTab => ({
  tabId: 'A', sessionId: 's1', title: 'Work', state, asked: { key: 'm1', at: START - LONG_WORK_MS }, endedAt: null, ...over });
const say = async (...tabs: WatchedTab[]) => { notifier.update(tabs, live); await vi.advanceTimersByTimeAsync(0); };
const settle = (ms = SETTLE_MS) => vi.advanceTimersByTimeAsync(ms);

beforeEach(() => {
  vi.useFakeTimers({ now: START });
  now = START; focused = false; on = true; sent = []; live = now - 60_000;
  notifier = createStateNotifier({ focused: async () => focused, on: () => on, send: (n) => sent.push(n) });
});
afterEach(() => { notifier.dispose(); vi.useRealTimers(); });

describe('1. the changes that are told', () => {
  it.each<[string, TaskState]>([
    ['waits for the person', asks('q1')], ['cannot reach the model', NETWORK], ['ended by an error', stopped('error')],
    ['restarted', stopped('restarted')], ['finished, 2 minutes after the last message', FINISHED],
    ['ended with something left, 2 minutes after the last message', LEFT],
  ])('%s', async (_, state) => {
    await say(tab(RUNNING));
    await say(tab(state));
    await settle();
    expect(kinds()).toEqual([[state.kind]]);
    await say(tab(state));
    await settle(60_000);
    expect(sent).toHaveLength(1);   // once per change
  });

  it.each<[string, TaskState, Partial<WatchedTab>]>([
    ['the person stopped it', stopped('you'), {}],
    ['its work goes on in the background', BACKGROUND, {}],
    ['finished just under 2 minutes after the last message', FINISHED, { asked: { key: 'm1', at: START - LONG_WORK_MS + 1 } }],
    ['finished with no message of the person', FINISHED, { asked: null }],
    ['something left just under 2 minutes after the last message', LEFT, { asked: { key: 'm1', at: START - LONG_WORK_MS + 1 } }],
  ])('not: %s', async (_, state, over) => {
    await say(tab(RUNNING, over));
    await say(tab(state, over));
    await settle(60_000);
    expect(sent).toEqual([]);
  });

  it('a wait is told however short the work was', async () => {
    const quick = { asked: { key: 'm1', at: START } };
    await say(tab(RUNNING, quick)); await say(tab(asks('q1'), quick)); await settle();
    expect(sent).toHaveLength(1);
  });

  const run: TaskState = { kind: 'waits_for_you', what: { type: 'run', id: 'r1', title: 'Build' } };
  it.each([['a Hive run', run], ['the model', NETWORK]] as [string, TaskState][])(
    'a wait for %s after another turn: it may be a new one', async (_, wait) => {
      await say(tab(RUNNING)); await say(tab(wait)); await settle();
      await say(tab(RUNNING)); await settle(); await say(tab(wait)); await settle();
      expect(sent).toHaveLength(2);
    });

  it('a second question is a change of its own', async () => {
    await say(tab(RUNNING)); await say(tab(asks('q1'))); await settle();
    await say(tab(asks('q2'))); await settle();
    expect(sent).toHaveLength(2);
  });

  it('work that finishes after it went on in the background', async () => {
    await say(tab(RUNNING)); await say(tab(BACKGROUND)); await settle(10_000);
    await say(tab(FINISHED)); await settle();
    expect(kinds()).toEqual([['finished']]);
  });

  it('a message with no usable time counts from when it was first seen, under its new id too', async () => {
    const asked = (key: string) => ({ asked: { key, at: null } });
    await say(tab(RUNNING, asked('m1')));
    await settle(LONG_WORK_MS - 1);
    await say(tab(FINISHED, asked('m1'))); await settle();
    expect(sent).toEqual([]);
    await say(tab(RUNNING, asked('m2')));
    await settle(LONG_WORK_MS);
    await say(tab(FINISHED, asked('m2'))); await settle();
    expect(sent).toHaveLength(1);
  });
});

describe('2. what is no change', () => {
  it('the first state seen of a tab, also after nothing was known', async () => {
    await say(tab(NONE)); await say(tab(asks('q1'))); await settle(60_000);
    expect(sent).toEqual([]);
  });

  it('`none` between a state and the same one; between two states it hides nothing', async () => {
    await say(tab(asks('q1'))); await say(tab(NONE)); await say(tab(asks('q1'))); await settle();
    expect(sent).toEqual([]);
    await say(tab(RUNNING)); await say(tab(NONE)); await say(tab(FINISHED)); await settle();
    expect(kinds()).toEqual([['finished']]);
  });

  it('another session opened in the tab; a new tab\'s first session goes on', async () => {
    await say(tab(RUNNING)); await say(tab(FINISHED, { sessionId: 's2' })); await settle();
    expect(sent).toEqual([]);
    await say(tab(RUNNING, { tabId: 'B', sessionId: undefined })); await say(tab(FINISHED, { tabId: 'B', sessionId: 's3' })); await settle();
    expect(sent).toHaveLength(1);
  });

  it('what is found once the backend is back; a change after that is one', async () => {
    await say(tab(RUNNING));
    live = null; await say(tab(RUNNING));
    live = Date.now(); await say(tab(asks('q1'))); await settle();
    expect(sent).toEqual([]);
    await say(tab(RUNNING)); await say(tab(asks('q2'))); await settle();
    expect(sent).toHaveLength(1);
  });

  it('a turn still shown running after the backend is back, though it ended before', async () => {
    live = START; await say(tab(RUNNING));
    await say(tab(stopped('restarted'), { endedAt: START - 1 })); await settle();
    expect(sent).toEqual([]);
    await say(tab(RUNNING)); await say(tab(stopped('error'), { endedAt: START + 1 })); await settle();
    expect(sent).toHaveLength(1);
    await say(tab(FINISHED)); await settle(); sent = [];
    await say(tab(stopped('crashed'), { endedAt: START - 1 })); await settle();   // its transcript caught up
    expect(sent).toEqual([]);
  });
});

describe('2b. a turn that ended before the backend was back, whose work ended after', () => {
  it.each<[string, TaskState]>([['finished', FINISHED], ['stopped early', stopped('turn_limit')]])('%s: told', async (_, state) => {
    live = START;
    await say(tab(BACKGROUND, { endedAt: START - 1 })); await say(tab(state, { endedAt: START - 1 })); await settle();
    expect(kinds()).toEqual([[state.kind]]);
  });
});

describe('3. the window', () => {
  it('in front when the state changes: the person saw it', async () => {
    focused = true;
    await say(tab(RUNNING)); await say(tab(asks('q1')));
    focused = false; await settle(60_000);
    expect(sent).toEqual([]);
  });

  it('in front by the time it would go out', async () => {
    await say(tab(RUNNING)); await say(tab(asks('q1')));
    focused = true; await settle(60_000);
    expect(sent).toEqual([]);
  });
});

describe('4. settle and grouping', () => {
  it('nothing before it settled, nothing for a state left again', async () => {
    await say(tab(RUNNING)); await say(tab(asks('q1')));
    await settle(SETTLE_MS - 1);
    expect(sent).toEqual([]);
    await say(tab(RUNNING)); await settle(60_000);
    expect(sent).toEqual([]);
  });

  it('a state not known when it would go out waits until it is', async () => {
    await say(tab(RUNNING)); await say(tab(FINISHED)); await say(tab(NONE)); await settle(10_000);
    expect(sent).toEqual([]);
    await say(tab(FINISHED)); await settle(0);
    expect(sent).toHaveLength(1);
  });

  it('changes within a few seconds go out as one', async () => {
    const b = { tabId: 'B', sessionId: 's2', title: 'Other' };
    await say(tab(RUNNING), tab(RUNNING, b));
    await say(tab(FINISHED), tab(RUNNING, b)); await settle(2_000);
    await say(tab(FINISHED), tab(asks('q1'), b)); await settle(SETTLE_MS);
    expect(kinds()).toEqual([['finished', 'waits_for_you']]);
  });

  it('changes that keep coming do not hold back the first', async () => {
    await say(tab(RUNNING), tab(RUNNING, { tabId: 'B', sessionId: 's2' })); await say(tab(FINISHED), tab(RUNNING, { tabId: 'B', sessionId: 's2' }));
    for (let i = 0; i < 4; i += 1) { await settle(2_000); await say(tab(FINISHED), tab(asks(`q${i}`), { tabId: 'B', sessionId: 's2' })); }
    expect(Date.now() - START).toBe(GROUP_MAX_MS);
    expect(kinds()[0]).toEqual(['finished']);
  });

  it('a tab closed meanwhile, or the setting off: nothing', async () => {
    await say(tab(RUNNING)); await say(tab(asks('q1'))); await say(); await settle(60_000);
    expect(sent).toEqual([]);
    on = false;
    await say(tab(RUNNING)); await say(tab(asks('q1'))); await settle(60_000);
    expect(sent).toEqual([]);
  });
});

describe('5. the words', () => {
  const one = (state: TaskState, title = 'Work') => noticeText(t, [{ title, state }]);

  it('one chat: its title, and what happened', () => {
    expect(one(FINISHED)).toEqual({ title: 'Work', body: 'Finished' });
    expect(one(LEFT).body).toMatch(/^Turn ended, \S+ things? left$/);   // never what it is
    expect(one(asks('q1')).body).toBe('Waiting for you: Which way?');
    expect(one({ kind: 'waits_for_you', what: { type: 'permission', id: 'p', title: 'Bash' } }).body).toBe('Waiting for you: approve Bash');
    expect(one(stopped('error')).body).toBe('Stopped before finishing: an error ended it');
    expect(one(NETWORK).body).toBe('Paused: continues by itself when the model can be reached');
  });

  it('several: how many, the ones that wait first, no question', () => {
    expect(noticeText(t, [{ title: 'A', state: FINISHED }, { title: 'B', state: asks('q1', 'Secret?') }]))
      .toEqual({ title: '2 chats have news', body: 'B · Waiting for you\nA · Finished' });
  });

  it('a title is one line of plain text, cut at a whole character; without one, the app\'s name', () => {
    expect(one(FINISHED, 'a\u202eb\n\u0007 c').title).toBe('a b c');
    expect(one(FINISHED, '😀'.repeat(200)).title).toBe(`${'😀'.repeat(79)}…`);
    expect(one(FINISHED, 'Plan \ud83d...').title).toBe('Plan ...');   // cut inside an emoji
    expect(one(FINISHED, ' ').title).toBe('SwarmAI');
    expect([...one(asks('q', 'x'.repeat(500))).body]).toHaveLength(160);
  });
});

describe('the person\'s last message', () => {
  const user = (id: string, over: Partial<Message> = {}): Message => ({ id, role: 'user', content: [], timestamp: id, ...over });
  it('is the newest one sent, and theirs; its key outlives the bubble\'s id', () => {
    const messages = [user('m1'), user('db', { metadata: { client_id: 'm2' } }), user('wake', { metadata: { origin: 'wake' } }),
      user('host', { metadata: { origin: 'host' } }), user('restart', { metadata: { origin: 'restart' } }),
      user('queued', { isQueued: true }), user('failed', { sendState: 'failed' })];
    expect(lastPersonMessage(messages)).toEqual({ key: 'm2', timestamp: 'db' });
    expect(lastPersonMessage([])).toBeNull();
  });
});
