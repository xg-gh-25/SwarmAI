/**
 * The reader of the task states (pages/chat/useTaskStates).
 *
 * Questions:
 *  1. do the facts follow the newest news (an idle that arrived before its background work,
 *     an ended agent, a session with no process, a Hive that does not answer);
 *  2. after a turn ends (or one this tab did not watch turns up), is nothing called finished
 *     on an answer from before that, about the runs or this machine's work, and is what is
 *     too old asked for once;
 *  3. is a tab found on load in the state it had live, with the time its turn ended;
 *  4. does the state's start move only when the state does.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, renderHook } from '@testing-library/react';
import type { ContentBlock, Message } from '../../../types';
import type { SwarmOutRun, SwarmOutRuns } from '../../../services/swarmOut';

vi.mock('../../../services/swarmOut', () => ({ swarmOutService: { runs: vi.fn(), fleet: vi.fn(async () => ({ hives: [] })) } }));
vi.mock('../../../services/chat', () => ({ chatService: { getStreamingState: vi.fn(async () => ({})) } }));

import { chatService } from '../../../services/chat';
import { swarmOutService } from '../../../services/swarmOut';
import { _resetSharedPolls } from '../../../components/swarm-out/runsPoll';
import { backgroundAgentsStore } from '../../../stores/backgroundAgentsStore';
import { messageStoreRegistry } from '../../../stores/MessageStore';
import { modelWaitStore } from '../../../stores/modelWaitStore';
import { sessionWorkStore, toSessionWork, type SessionWork } from '../../../stores/sessionWorkStore';
import { useSwarmOutAsks } from '../../../stores/mainPlaceStore';
import { SWARM_OUT_TAB_ID } from '../swarmOut';
import { taskFactsOf, useTaskStates, type TaskSources, type TaskTab } from '../useTaskStates';

const runsFn = vi.mocked(swarmOutService.runs);
const ENDED = '2026-12-01T10:00:05.000Z';
const reply = (...content: unknown[]): Message[] => [
  { id: 'u', role: 'user', content: [{ type: 'text', text: 'go' }], timestamp: ENDED },
  { id: 'a', role: 'assistant', content: content as ContentBlock[], timestamp: ENDED }];
const DONE = reply({ type: 'text', text: 'ok' }, { type: 'turn_outcome', ended: 'completed', at: ENDED });
const tabOf = (over: Partial<TaskTab> = {}): TaskTab => ({
  id: 'A', title: 'Work', sessionId: 's1', activity: 'idle', activitySeq: 5, localSending: false, messages: [],
  pendingQuestion: null, pendingPermissionRequestId: null, ...over });
const work = (over: object = {}, entry?: unknown, at?: number): SessionWork => toSessionWork(
  { activity: 'idle', activity_seq: 5, background_work: false, background_tasks: [], ...over }, entry as never,
  at ?? (vi.isFakeTimers() ? Date.now() : 1000));
const run = (id: string, over: Partial<SwarmOutRun> = {}) => ({
  dispatch_id: id, hive_id: 'h', hive: 'h', session_id: `hs-${id}`, title: `task ${id}`, origin: 'swarm-out', sent_at: ENDED,
  state: 'running', state_reason: '', stage: 'running', actions: [], why: null, result: null, settle: null,
  dispatched_from: 's1', owner_session: 's1', needs_person: false, ...over }) as unknown as SwarmOutRun;
const answer = (...runs: SwarmOutRun[]): SwarmOutRuns => ({ runs, asks: [], answered: [], errors: [] });

describe('1. the facts of one tab', () => {
  const src = (over: Partial<TaskSources> = {}): TaskSources => ({
    work: { bySession: new Map([['s1', work()]]), loaded: true, readAt: 1000, failedAt: 0 }, agents: [],
    runs: { data: answer(), failed: false, askedAt: 2000 }, messages: DONE, turnEndedAt: 500, workEndedAt: 0, busySeq: 4, now: Date.parse(ENDED), ...over });
  const held = (w: SessionWork, over: object = {}) => ({ work: { bySession: new Map([['s1', w]]), loaded: true, readAt: 1000, failedAt: 0, ...over } });

  it('all quiet: every source known', () => {
    const f = taskFactsOf(tabOf(), src());
    expect([f.running, f.prompt, f.work, f.runs.source]).toEqual([false, null, { source: 'known', items: [] }, 'known']);
  });

  it('an idle newer than the work held: the work is not known yet', () => {
    expect(taskFactsOf(tabOf({ activitySeq: 6 }), src()).work.source).toBe('loading');
  });

  it('an answer about the work from before the turn ended is not about it: by its time, or its seq', () => {
    const before = { turnEndedAt: 1500, busySeq: 5 };
    expect(taskFactsOf(tabOf(), src(before)).work.source).toBe('loading');
    expect(taskFactsOf(tabOf(), src({ ...before, busySeq: 4 })).work.source).toBe('known');        // the push that ended it
    expect(taskFactsOf(tabOf(), src({ ...before, turnEndedAt: 1000 })).work.source).toBe('known');  // a read since
    const unlisted = { bySession: new Map(), loaded: true, readAt: 1000, failedAt: 0 };
    expect(taskFactsOf(tabOf(), src({ ...before, work: unlisted })).work.source).toBe('loading');
  });

  it('a newer activity in the store wins over the tab\'s', () => {
    const f = taskFactsOf(tabOf(), src(held(work({ activity: 'streaming', activity_seq: 7 }))));
    expect(f.running).toBe(true);
  });

  it('commands by the title the CLI gave; an agent once, an ended one not at all', () => {
    const tasks = [{ id: 't1', tool_use_id: 'live', title: 'Review' }, { id: 't2', tool_use_id: 'over', title: 'Old' },
      { id: 't3', tool_use_id: 'bash', title: 'Build the app' }];
    const f = taskFactsOf(tabOf(), src({ ...held(work({ background_work: true, background_tasks: tasks })), agents: [
      { toolUseId: 'live', description: 'Review the parser', status: 'running' },
      { toolUseId: 'over', description: 'Old one', status: 'completed' }] }));
    expect(f.work.items).toEqual([{ type: 'agent', id: 'live', title: 'Review the parser' },
      { type: 'command', id: 't3', title: 'Build the app' }]);
  });

  it('with a turn open: what it still waits on itself is not background; what returned or began earlier is', () => {
    const task = (id: string, tool: string | null, kind = 'local_bash') => ({ id, tool_use_id: tool, title: id, kind, started_at: 7 });
    const messages = reply({ type: 'tool_use', id: 'open', name: 'Bash', input: {} },
      { type: 'tool_use', id: 'returned', name: 'Bash', input: {} }, { type: 'tool_result', toolUseId: 'returned' });
    const items = (activity: string) => taskFactsOf(tabOf({ activity: activity as never }), src({ messages,
      ...held(work({ activity, background_work: true, background_tasks: [task('own', 'open'), task('watch', 'returned'),
        task('older', 'not-here'), task('helper', 'x', 'local_agent')] })),
      agents: [{ toolUseId: 'bg', description: 'Review', status: 'running', startedAt: 3 }] })).work.items;
    expect(items('streaming')).toEqual([{ type: 'agent', id: 'bg', title: 'Review', startedAt: 3 },
      { type: 'command', id: 'watch', title: 'watch', startedAt: 7 }, { type: 'command', id: 'older', title: 'older', startedAt: 7 }]);
    expect(items('idle')).toHaveLength(5);
    // the window just loaded: the reply that runs is not on screen, so neither is its call
    messages.pop();
    expect(items('streaming')).toEqual([{ type: 'agent', id: 'bg', title: 'Review', startedAt: 3 }]);
    expect(taskFactsOf(tabOf({ activity: 'streaming' as never }), src(held(work({ activity: 'streaming', background_work: true })))).work.items).toEqual([]);
  });

  it('work with nothing to name (a turn about to start) still counts', () => {
    expect(taskFactsOf(tabOf(), src(held(work({ background_work: true })))).work.items).toEqual([{ type: 'command', id: '', title: '' }]);
  });

  it('a session the daemon does not list runs nothing; before the first read, and for a Hive session, that is not known', () => {
    const none = { bySession: new Map(), loaded: true, readAt: 1000, failedAt: 0 };
    expect(taskFactsOf(tabOf(), src({ work: none })).work.source).toBe('known');
    expect(taskFactsOf(tabOf(), src({ work: { ...none, loaded: false } })).work.source).toBe('loading');
    expect(taskFactsOf(tabOf({ id: 'hive-session:s1' }), src({ work: none })).work.source).toBe('loading');
    expect(taskFactsOf(tabOf(), src({ work: { ...none, failedAt: 9 } })).work.source).toBe('failed');
  });

  it('a failed read, a Hive that does not answer, an older backend: not known', () => {
    expect(taskFactsOf(tabOf(), src(held(work(), { failedAt: 2000 }))).work.source).toBe('failed');
    expect(taskFactsOf(tabOf(), src(held(work({ relay_connected: false })))).work.source).toBe('failed');
    expect(taskFactsOf(tabOf(), src(held(work({ background_work: undefined })))).work.source).toBe('loading');
    const lost = (at: number) => tabOf({ _postDisconnectUncertain: true, _postDisconnectAt: at });
    expect(taskFactsOf(lost(1500), src()).work.source).toBe('loading');
    expect(taskFactsOf(lost(900), src()).work.source).toBe('known');       // a whole read since then
  });

  it('an open question by its words, an approval by its tool; a card left over asks nothing', () => {
    const q = { toolUseId: 'q1', questions: [{ question: 'Which way?', header: 'Way', multiSelect: false, options: [] }] };
    const waiting = work({ activity: 'waiting_input' }, { waitingInput: true, pendingQuestion: q, pendingPermission: null });
    expect(taskFactsOf(tabOf({ activity: 'waiting_input' }), src(held(waiting))).prompt)
      .toEqual({ type: 'question', id: 'q1', title: 'Which way?' });
    const perm = work({ activity: 'waiting_input' }, { waitingInput: true, pendingQuestion: null,
      pendingPermission: { requestId: 'p1', toolName: 'Bash', toolInput: {}, reason: '', options: [] } });
    expect(taskFactsOf(tabOf({ activity: 'waiting_input' }), src(held(perm))).prompt).toEqual({ type: 'permission', id: 'p1', title: 'Bash' });
    const change = work({ activity: 'waiting_input' }, { waitingInput: true, pendingQuestion: null,
      pendingPermission: { requestId: 'p1', toolName: 'approved_change', toolInput: {}, reason: '', options: [] } });
    expect(taskFactsOf(tabOf({ activity: 'waiting_input' }), src(held(change))).prompt?.title, 'no code name is shown').toBe('');
    expect(taskFactsOf(tabOf({ pendingQuestion: q as never }), src()).prompt).toBeNull();
    // just answered: the turn goes on
    expect(taskFactsOf(tabOf({ activity: 'streaming', activitySeq: 6 }), src(held(waiting))).prompt).toBeNull();
  });

  it('a queued message, from the server\'s list or just sent', () => {
    expect(taskFactsOf(tabOf({ _serverQueue: [{}] as never }), src()).queued).toBe(true);
    expect(taskFactsOf(tabOf({ _queuedLocal: new Map([['c', undefined]]) }), src()).queued).toBe(true);
  });

  it('the runs it answers for: live ones by title, the one that waits on the person apart', () => {
    const f = taskFactsOf(tabOf(), src({ runs: { failed: false, askedAt: 1000, data: answer(run('a'), run('b', { needs_person: true }),
      run('x', { owner_session: 'other' })) } }));
    expect(f.runs.waiting?.id).toBe('b');
    expect(f.runs.live.map((r) => r.title).sort()).toEqual(['task a', 'task b']);
  });
});

describe('the hook', () => {
  let tabs: Map<string, TaskTab>;
  const use = () => renderHook(({ ids }: { ids: string[] }) => useTaskStates(ids, (id) => tabs.get(id)), { initialProps: { ids: ['A'] } });
  const flush = async () => { await act(async () => { await vi.advanceTimersByTimeAsync(50); }); };

  beforeEach(() => {
    vi.useFakeTimers({ now: Date.parse('2026-12-01T12:00:00Z') });
    _resetSharedPolls(); sessionWorkStore.reset(); backgroundAgentsStore.reset(); messageStoreRegistry.clear();
    vi.mocked(chatService.getStreamingState).mockClear();
    runsFn.mockReset(); runsFn.mockResolvedValue(answer());
    tabs = new Map([['A', tabOf()]]);
    messageStoreRegistry.getOrCreate('A').replace(DONE);
  });
  afterEach(() => { cleanup(); vi.useRealTimers(); });

  it('3. a tab found on load: nothing until every source answered, then finished since its turn ended', async () => {
    const h = use();
    expect(h.result.current.A.state.kind).toBe('none');
    expect(chatService.getStreamingState).toHaveBeenCalledTimes(1);   // the first answer, asked for once
    await flush();
    expect(h.result.current.A.state.kind).toBe('none');               // the runs answered, the sessions did not
    act(() => sessionWorkStore.applySnapshot({ s1: work() }, Date.now()));
    expect(h.result.current.A).toMatchObject({ tabId: 'A', sessionId: 's1', title: 'Work', state: { kind: 'finished' },
      enteredAt: Date.parse(ENDED) });
  });

  it('3. an answer that lists what is left, found on load: left since its turn ended', async () => {
    messageStoreRegistry.getOrCreate('A').replace(reply({ type: 'text', text: 'ok\n```left\nPush it: waits for you\n```' },
      { type: 'turn_outcome', ended: 'completed', at: ENDED }));
    const h = use();
    await flush();
    act(() => sessionWorkStore.applySnapshot({ s1: work() }, Date.now()));
    expect(h.result.current.A).toMatchObject({ state: { kind: 'left', items: ['Push it: waits for you'] }, enteredAt: Date.parse(ENDED) });
  });

  it('2. a turn that ends asks for the runs once and is not called finished on the answer before', async () => {
    act(() => sessionWorkStore.applySnapshot({ s1: work() }, Date.now()));
    const h = use();
    await flush();
    expect(h.result.current.A.state.kind).toBe('finished');
    tabs.set('A', tabOf({ activity: 'streaming', activitySeq: 6 }));
    h.rerender({ ids: ['A'] });
    expect(h.result.current.A.state.kind).toBe('running');
    await flush();
    const before = runsFn.mock.calls.length;
    let release: (d: SwarmOutRuns) => void = () => {};
    runsFn.mockReturnValueOnce(new Promise((r) => { release = r; }));
    tabs.set('A', tabOf({ activitySeq: 7 }));
    act(() => sessionWorkStore.apply('s1', work({ activity_seq: 7 })));
    h.rerender({ ids: ['A'] });
    expect(h.result.current.A.state.kind).toBe('none');
    await flush();
    expect(runsFn.mock.calls.length).toBe(before + 1);
    expect(h.result.current.A.state.kind).toBe('none');
    await act(async () => { release(answer(run('new'))); });          // the turn had sent a run
    expect(h.result.current.A.state).toMatchObject({ kind: 'background', items: [{ type: 'run', title: 'task new' }] });
    expect(h.result.current.A.runs).toEqual({ runs: 1, live: 1, waits: false });
  });

  it('2. an answer about the work from before the turn: asked for again, never finished on it', async () => {
    act(() => sessionWorkStore.applySnapshot({ s1: work() }, Date.now()));
    const h = use();
    await flush();
    vi.mocked(chatService.getStreamingState).mockClear();
    // no push arrives: the send's own request carries the turn, the session stays idle at seq 5
    tabs.set('A', tabOf({ localSending: true }));
    h.rerender({ ids: ['A'] });
    await flush();
    tabs.set('A', tabOf());
    h.rerender({ ids: ['A'] });
    await flush();
    expect(h.result.current.A.state.kind).toBe('none');
    expect(chatService.getStreamingState).toHaveBeenCalledTimes(1);
    act(() => sessionWorkStore.applySnapshot({ s1: toSessionWork({ activity: 'idle', activity_seq: 7, background_work: true,
      background_tasks: [{ id: 't', tool_use_id: null, title: 'Build' }] }, undefined, Date.now()) }, Date.now()));
    expect(h.result.current.A.state).toMatchObject({ kind: 'background', items: [{ title: 'Build' }] });
  });

  it('2. the answer asked for says the same as before: it still ends the wait', async () => {
    act(() => sessionWorkStore.applySnapshot({}, Date.now()));
    const h = use();
    await flush();
    act(() => sessionWorkStore.applySnapshot({}, Date.now()));
    expect(h.result.current.A.state.kind).toBe('finished');
  });

  it('2. another session shown in the tab: what was asked for before says nothing of it', async () => {
    act(() => sessionWorkStore.applySnapshot({ s1: work(), s2: work() }, Date.now()));
    const h = use();
    await flush();
    const before = runsFn.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    runsFn.mockResolvedValueOnce(answer(run('new', { owner_session: 's2', dispatched_from: 's2' })));
    tabs.set('A', tabOf({ sessionId: 's2' }));
    h.rerender({ ids: ['A'] });
    expect(h.result.current.A.state.kind).toBe('none');
    await flush();
    expect(runsFn.mock.calls.length).toBe(before + 1);
    expect(h.result.current.A.state.kind).toBe('background');
  });

  it('2. a turn this tab did not watch turns up in the transcript: asked for again', async () => {
    act(() => sessionWorkStore.applySnapshot({ s1: work() }, Date.now()));
    const h = use();
    await flush();
    const before = runsFn.mock.calls.length;
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    messageStoreRegistry.get('A')!.replace(reply({ type: 'text', text: 'more' },
      { type: 'turn_outcome', ended: 'completed', at: '2026-12-01T12:00:01Z' }));
    await flush();
    expect(runsFn.mock.calls.length).toBe(before + 1);
    expect(h.result.current.A.state.kind).toBe('none');       // this machine's work is still to be read
  });

  it('2. the transcript arrives after every other answer: what is too old is asked for at once, with nothing else re-rendering', async () => {
    messageStoreRegistry.get('A')!.replace([]);
    act(() => sessionWorkStore.applySnapshot({ s1: work() }, Date.now()));
    const h = use();
    await flush();
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    vi.mocked(chatService.getStreamingState).mockClear();
    const before = runsFn.mock.calls.length;
    act(() => { messageStoreRegistry.get('A')!.replace(DONE); });
    await flush();
    expect([runsFn.mock.calls.length - before, vi.mocked(chatService.getStreamingState).mock.calls.length]).toEqual([1, 1]);
    act(() => sessionWorkStore.applySnapshot({ s1: work() }, Date.now()));
    expect(h.result.current.A.state.kind).toBe('finished');
  });

  it('2. background work that ends with no turn of its own: the runs are asked for before anything is finished', async () => {
    act(() => sessionWorkStore.applySnapshot({ s1: work() }, Date.now()));
    const h = use();
    await flush();
    act(() => backgroundAgentsStore.apply('s1', [{ toolUseId: 'a', description: 'One', status: 'running' }]));
    expect(h.result.current.A.state.kind).toBe('background');
    await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
    const before = runsFn.mock.calls.length;
    runsFn.mockResolvedValueOnce(answer(run('new')));           // the agent had sent one
    act(() => backgroundAgentsStore.apply('s1', []));
    expect(h.result.current.A.state.kind).not.toBe('finished');
    await flush();
    expect(runsFn.mock.calls.length).toBe(before + 1);
    expect(h.result.current.A.state).toMatchObject({ kind: 'background', items: [{ title: 'task new' }] });
  });

  it('4. enteredAt: a turn it missed begins its own state', async () => {
    act(() => sessionWorkStore.applySnapshot({ s1: work() }, Date.now()));
    const h = use();
    await flush();
    messageStoreRegistry.get('A')!.replace(reply({ type: 'text', text: 'more' },
      { type: 'turn_outcome', ended: 'completed', at: '2026-12-01T11:59:00.000Z' }));
    await flush();
    act(() => sessionWorkStore.applySnapshot({ s1: work() }, Date.now()));
    expect(h.result.current.A).toMatchObject({ state: { kind: 'finished' }, enteredAt: Date.parse('2026-12-01T11:59:00.000Z') });
  });

  it('4. enteredAt: a source that fails for a moment does not restart the state', async () => {
    act(() => sessionWorkStore.applySnapshot({ s1: work() }, Date.now()));
    const h = use();
    await flush();
    const began = h.result.current.A.enteredAt;
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    act(() => sessionWorkStore.fail());
    expect(h.result.current.A).toMatchObject({ state: { kind: 'none' }, enteredAt: null });
    await act(async () => { await vi.advanceTimersByTimeAsync(10); });
    act(() => sessionWorkStore.applySnapshot({ s1: toSessionWork({ activity: 'idle', activity_seq: 5, background_work: false }, undefined, Date.now()) }, Date.now()));
    expect(h.result.current.A).toMatchObject({ state: { kind: 'finished' }, enteredAt: began });
  });

  it('4. enteredAt: one more agent keeps it, another state moves it', async () => {
    act(() => sessionWorkStore.applySnapshot({ s1: work() }, Date.now()));
    const h = use();
    await flush();
    act(() => backgroundAgentsStore.apply('s1', [{ toolUseId: 'a', description: 'One', status: 'running' }]));
    const began = h.result.current.A.enteredAt;
    expect(h.result.current.A.state.kind).toBe('background');
    expect(began).toBe(Date.now());
    await act(async () => { await vi.advanceTimersByTimeAsync(5000); });
    act(() => backgroundAgentsStore.apply('s1', [{ toolUseId: 'a', description: 'One', status: 'running' },
      { toolUseId: 'b', description: 'Two', status: 'running' }]));
    expect(h.result.current.A.enteredAt).toBe(began);
    act(() => backgroundAgentsStore.apply('s1', []));
    await flush();
    expect(h.result.current.A.state.kind).toBe('finished');
    expect(h.result.current.A.enteredAt).toBeGreaterThan(began!);
  });

  it('a turn that waits for the model says so while it waits, then how it ended', async () => {
    messageStoreRegistry.get('A')!.replace(reply({ type: 'turn_outcome', ended: 'error', code: 'MODEL_REGION_BLOCKED', message: 'x', at: ENDED }));
    act(() => sessionWorkStore.applySnapshot({ s1: work() }, Date.now()));
    const h = use();
    await flush();
    act(() => modelWaitStore.apply('s1', { kind: 'region', outcomeAt: ENDED }));
    expect(h.result.current.A.state).toEqual({ kind: 'waits_network', why: 'network' });
    act(() => modelWaitStore.apply('s1', { kind: 'credentials', outcomeAt: ENDED }));
    expect(h.result.current.A.state).toEqual({ kind: 'waits_network', why: 'credentials' });
    act(() => modelWaitStore.apply('s1', null));
    await flush();
    act(() => sessionWorkStore.applySnapshot({ s1: work() }, Date.now()));
    expect(h.result.current.A.state).toMatchObject({ kind: 'stopped_early', why: 'error', code: 'MODEL_REGION_BLOCKED' });
  });

  it('Swarm Out\'s own conversation asks only for a question of its own, not for a run it sent that waits', async () => {
    runsFn.mockResolvedValue(answer(run('r', { stage: 'awaiting', state: 'stopped', needs_person: true })));
    tabs.set(SWARM_OUT_TAB_ID, tabOf({ id: SWARM_OUT_TAB_ID, messages: DONE }));
    const asks = renderHook(() => useSwarmOutAsks());
    const h = renderHook(() => useTaskStates([SWARM_OUT_TAB_ID], (id) => tabs.get(id)));
    await act(async () => { sessionWorkStore.apply('s1', work()); await Promise.resolve(); });
    expect(h.result.current[SWARM_OUT_TAB_ID].state).toMatchObject({ kind: 'waits_for_you', what: { type: 'run' } });
    expect(asks.result.current).toBe(false);
    tabs.set(SWARM_OUT_TAB_ID, tabOf({ id: SWARM_OUT_TAB_ID, messages: DONE, activity: 'waiting_input', activitySeq: 9 }));
    await act(async () => { h.rerender(); });
    expect(asks.result.current).toBe(true);
  });

  it('every open tab, each from its own session', async () => {
    tabs.set('B', tabOf({ id: 'B', sessionId: 's2', title: 'Other', localSending: true }));
    const h = renderHook(() => useTaskStates(['A', 'B'], (id) => tabs.get(id)));
    act(() => sessionWorkStore.applySnapshot({ s1: work(), s2: work() }, Date.now()));
    await flush();
    expect([h.result.current.A.state.kind, h.result.current.B.state.kind]).toEqual(['finished', 'running']);
  });

  it('the answer keeps its identity while it says the same', async () => {
    act(() => sessionWorkStore.applySnapshot({ s1: work() }, Date.now()));
    const h = use();
    await flush();
    const first = h.result.current;
    h.rerender({ ids: ['A'] });
    expect(h.result.current).toBe(first);
  });
});
