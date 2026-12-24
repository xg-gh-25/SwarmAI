/**
 * The wiring of the system notifications (pages/chat/useStateNotifications,
 * services/systemNotifications), with the shell's commands mocked.
 *
 * Questions:
 *  1. does a change reach the shell, with the person's last message and the turn's end read
 *     from the transcript;
 *  2. is nothing asked of the system before there is something to tell, and nothing shown
 *     when it refuses or the setting is off;
 *  3. at start-up and after a reconnect, does the first whole read set what later changes
 *     are compared with, also when that read changes nothing;
 *  4. does the web UI do nothing at all.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, renderHook } from '@testing-library/react';
import '../../../i18n';
import type { BackendStatus, Message } from '../../../types';

const { invoke, isFocused } = vi.hoisted(() => ({ invoke: vi.fn(), isFocused: vi.fn() }));
vi.mock('@tauri-apps/api/core', () => ({ invoke }));
vi.mock('@tauri-apps/api/window', () => ({ getCurrentWindow: () => ({ isFocused }) }));
vi.mock('../../../services/chat', () => ({ chatService: { getStreamingState: vi.fn(async () => ({})) } }));

import { chatService } from '../../../services/chat';
import { setNotificationsOn } from '../../../services/systemNotifications';
import { messageStoreRegistry } from '../../../stores/MessageStore';
import { sessionWorkStore } from '../../../stores/sessionWorkStore';
import type { TaskState } from '../taskState';
import type { TabTaskState } from '../useTaskStates';
import { useStateNotifications } from '../useStateNotifications';

const START = Date.parse('2026-12-01T12:00:00Z');
const RUNNING: TaskState = { kind: 'running' };
const ASKS: TaskState = { kind: 'waits_for_you', what: { type: 'question', id: 'q', title: 'Which way?' } };
const states = (state: TaskState, tabId = 'A'): Record<string, TabTaskState> =>
  ({ [tabId]: { tabId, sessionId: 's1', title: 'Work', state, enteredAt: null, runs: null } });
const transcript = (askedAt: number, endedAt?: number): Message[] => [
  { id: 'u', role: 'user', content: [{ type: 'text', text: 'go' }], timestamp: new Date(askedAt).toISOString() },
  ...(endedAt ? [{ id: 'a', role: 'assistant' as const, timestamp: '', content: [
    { type: 'turn_outcome', ended: 'completed', at: new Date(endedAt).toISOString() }] as never }] : [])];
const shown = () => invoke.mock.calls.filter(([c]) => c === 'notification_show').map(([, args]) => args);

type Props = { s: Record<string, TabTaskState>; backend: BackendStatus };
const use = (s: Record<string, TabTaskState>, backend: BackendStatus = 'connected') =>
  renderHook(({ s: st, backend: b }: Props) => useStateNotifications(st, b), { initialProps: { s, backend } as Props });
const readSessions = () => act(() => sessionWorkStore.applySnapshot({}, Date.now()));
const wait = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
let permission: string;

beforeEach(() => {
  vi.useFakeTimers({ now: START });
  (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__ = {};
  localStorage.clear(); sessionWorkStore.reset(); messageStoreRegistry.clear();
  permission = 'granted';
  invoke.mockReset(); invoke.mockImplementation(async (c: string) => (c === 'notification_permission' ? permission : undefined));
  isFocused.mockReset(); isFocused.mockResolvedValue(false);
  vi.mocked(chatService.getStreamingState).mockClear();
});
afterEach(() => { cleanup(); delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__; vi.useRealTimers(); });

describe('1. and 2. a change reaches the shell', () => {
  const change = async (to: TaskState, from: TaskState = RUNNING) => {
    const h = use(states(from));
    readSessions();
    await wait(0);
    h.rerender({ s: states(to), backend: 'connected' });
    await wait(5_000);
    return h;
  };

  it('with its words; the system is asked nothing before that', async () => {
    const h = use(states(RUNNING));
    readSessions();
    await wait(5_000);
    expect(invoke).not.toHaveBeenCalled();
    h.rerender({ s: states(ASKS), backend: 'connected' });
    await wait(5_000);
    expect(shown()).toEqual([{ title: 'Work', body: 'Waiting for you: Which way?' }]);
  });

  it('finished: only when the last message is 2 minutes old', async () => {
    messageStoreRegistry.getOrCreate('A').replace(transcript(START - 119_000));
    const h = await change({ kind: 'finished' });
    expect(shown()).toEqual([]);
    h.unmount();
    messageStoreRegistry.getOrCreate('A').replace(transcript(START - 120_000));
    sessionWorkStore.reset();
    await change({ kind: 'finished' });
    expect(shown()).toEqual([{ title: 'Work', body: 'Finished' }]);
  });

  it('a Hive session\'s stored times are not this machine\'s', async () => {
    messageStoreRegistry.getOrCreate('hive-session:s1').replace(transcript(START - 8 * 3_600_000));
    const h = use(states(RUNNING, 'hive-session:s1'));
    readSessions();
    h.rerender({ s: states({ kind: 'finished' }, 'hive-session:s1'), backend: 'connected' });
    await wait(5_000);
    expect(shown()).toEqual([]);
  });

  it('...they count from when they arrive here, though no state changes with them', async () => {
    const id = 'hive-session:s1';
    const h = use(states(RUNNING, id));
    readSessions();
    act(() => messageStoreRegistry.getOrCreate(id).replace(transcript(START - 8 * 3_600_000)));
    await wait(50);                       // the store tells its readers a frame later
    await wait(120_000);
    h.rerender({ s: states({ kind: 'finished' }, id), backend: 'connected' });
    await wait(5_000);
    expect(shown()).toHaveLength(1);
  });

  it('not when the system refuses, not when the setting is off; when it has not asked, or does not say, yes', async () => {
    permission = 'denied'; (await change(ASKS)).unmount();
    expect(shown()).toEqual([]);
    permission = 'prompt'; sessionWorkStore.reset(); (await change(ASKS)).unmount();
    expect(shown()).toHaveLength(1);
    permission = 'unknown'; sessionWorkStore.reset(); (await change(ASKS)).unmount();
    expect(shown()).toHaveLength(2);
    setNotificationsOn(false); invoke.mockClear(); sessionWorkStore.reset(); await change(ASKS);
    expect(invoke).not.toHaveBeenCalled();
  });

  it('not while the window is in front', async () => {
    isFocused.mockResolvedValue(true);
    await change(ASKS);
    expect(invoke).not.toHaveBeenCalled();
  });
});

describe('3. start-up and reconnect', () => {
  it('before the first whole read nothing is a change', async () => {
    const h = use(states(RUNNING));
    expect(chatService.getStreamingState).toHaveBeenCalledTimes(1);
    h.rerender({ s: states(ASKS), backend: 'connected' });
    await wait(5_000);
    readSessions();
    await wait(5_000);
    expect(shown()).toEqual([]);
  });

  it('a reconnect starts anew, from a read sent since; one that changes nothing counts', async () => {
    const h = use(states(RUNNING));
    readSessions();
    await wait(1_000);
    h.rerender({ s: states(RUNNING), backend: 'disconnected' });
    await wait(1_000);
    h.rerender({ s: states(RUNNING), backend: 'connected' });
    expect(chatService.getStreamingState).toHaveBeenCalledTimes(2);
    h.rerender({ s: states(ASKS), backend: 'connected' });
    await wait(5_000);
    readSessions();                       // the same answer as before: still the first since
    await wait(5_000);
    expect(shown()).toEqual([]);
    h.rerender({ s: states(RUNNING), backend: 'connected' });
    h.rerender({ s: states(ASKS), backend: 'connected' });
    await wait(5_000);
    expect(shown()).toHaveLength(1);
  });

  it('that read alone sets what the next change is compared with', async () => {
    const held = states(RUNNING);
    const h = use(held);
    readSessions();
    h.rerender({ s: held, backend: 'disconnected' });
    await wait(1_000);
    h.rerender({ s: held, backend: 'connected' });
    readSessions();                       // says the same and changes no state: no other render follows
    h.rerender({ s: states(ASKS), backend: 'connected' });
    await wait(5_000);
    expect(shown()).toHaveLength(1);
  });

  it('a turn that ended while the backend was away', async () => {
    messageStoreRegistry.getOrCreate('A').replace(transcript(START - 600_000, START - 1_000));
    const h = use(states(RUNNING));
    readSessions();
    h.rerender({ s: states({ kind: 'finished' }), backend: 'connected' });
    await wait(5_000);
    expect(shown()).toEqual([]);
  });

  it('a slow backend is not one that was away', async () => {
    const h = use(states(RUNNING));
    readSessions();
    h.rerender({ s: states(RUNNING), backend: 'degraded' });
    h.rerender({ s: states(ASKS), backend: 'connected' });
    await wait(5_000);
    expect(shown()).toHaveLength(1);
  });
});

it('4. the web UI: nothing is read, asked or shown', async () => {
  delete (window as unknown as Record<string, unknown>).__TAURI_INTERNALS__;
  const h = use(states(RUNNING));
  readSessions();
  h.rerender({ s: states(ASKS), backend: 'connected' });
  await wait(5_000);
  expect(chatService.getStreamingState).not.toHaveBeenCalled();
  expect(isFocused).not.toHaveBeenCalled();
  expect(invoke).not.toHaveBeenCalled();
});
