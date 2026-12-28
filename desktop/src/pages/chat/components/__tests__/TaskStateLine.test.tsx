/**
 * The line above the chat input and the tab header's mark, from one task state.
 *
 * Questions: does each state say its words on the line and carry the same sentence on the
 * tab; is Continue on screen exactly once for a failed turn; does a name go to its thing;
 * is the line silent (its height kept) where a notice says the same or nothing is known;
 * is what runs in the background said in every state, a running turn included, and can one
 * be found and stopped alone from its list, which moves nothing and which Escape closes;
 * are the colours the ones the states have.
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import i18n from '../../../../i18n';
import type { ContentBlock, Message } from '../../../../types';
import { chatService } from '../../../../services/chat';
import { backgroundAgentsStore } from '../../../../stores/backgroundAgentsStore';
import { tabNoticeStore } from '../../../../stores/tabNoticeStore';
import { OPEN_CANVAS_RUNS_EVENT } from '../../../../utils/canvasRuns';
import { FOCUS_AGENT_EVENT, FOCUS_PROMPT_EVENT } from '../../agentFocus';
import { deriveTaskState, readLastTurn, type TaskFacts, type TaskState } from '../../taskState';
import type { TabTaskState } from '../../useTaskStates';
import { SessionTab } from '../SessionTab';
import { TaskStateLine } from '../TaskStateLine';

vi.mock('../../../../contexts/HealthContext', () => ({ useHealth: () => ({ health: { status: 'connected' }, triggerHealthCheck: vi.fn() }) }));
import { ChatErrorMessage } from '../../../../components/chat/ChatErrorMessage';

// asks the backend; its own test is ../shortTitle.test.tsx
vi.mock('../../shortTitle', () => ({ useShortTitle: () => null }));

const task = (state: TaskState, over: Partial<TabTaskState> = {}): TabTaskState =>
  ({ tabId: 'A', sessionId: 's1', title: 'Work', state, enteredAt: 1, runs: null,
    background: state.kind === 'background' ? state.items : [], ...over });
const both = (t: TabTaskState | undefined, over: { canSend?: boolean; onContinue?: () => void; onStop?: (id: string) => Promise<boolean> } = {}) => render(
  <>
    <SessionTab tab={{ id: 'A', title: 'Work', agentId: 'a', isNew: false, sessionId: 's1' }} isActive onSelect={vi.fn()} onClose={vi.fn()} task={t} />
    <TaskStateLine task={t} canSend={over.canSend ?? true} onContinue={over.onContinue ?? vi.fn()} onStopBackground={over.onStop ?? vi.fn(async () => true)} />
  </>);
const line = () => screen.getByTestId('task-state-line');
const words = () => within(line()).getByRole('status').textContent;
const mark = () => screen.getByRole('tab').querySelector('[data-task-mark]');

const AGENT = { type: 'agent' as const, id: 'toolu_a', title: 'Review the parser' };
const CMD = { type: 'command' as const, id: 't1', title: 'Build the app' };
const RUN = { type: 'run' as const, id: 'so_1', title: 'Port the tests' };

beforeAll(async () => { await i18n.changeLanguage('en'); });
beforeEach(() => { tabNoticeStore.clearTab('A'); });
afterEach(async () => { cleanup(); await i18n.changeLanguage('en'); });

describe('the header and the line say one thing', () => {
  it.each<[string, TaskState, string]>([
    ['a question', { kind: 'waits_for_you', what: { type: 'question', id: 'q', title: 'Which way?' } }, 'Waiting for you: Which way?'],
    ['an approval', { kind: 'waits_for_you', what: { type: 'permission', id: 'p', title: 'Bash' } }, 'Waiting for you: approve Bash'],
    ['an unnamed question', { kind: 'waits_for_you', what: { type: 'question', id: null, title: '' } }, 'Waiting for you: your answer'],
    ['work that goes on', { kind: 'background', items: [AGENT, CMD, RUN] }, '2 in background, 1 Hive run: Review the parser, Build the app'],
    ['Hive runs alone', { kind: 'background', items: [RUN, { ...RUN, id: 'so_2', title: 'Clean the docs' }] }, '2 Hive runs: Port the tests, Clean the docs'],
    ['work with no name', { kind: 'background', items: [{ ...CMD, title: '' }] }, '1 in background'],
    ['a turn waiting for the network', { kind: 'waits_network', why: 'network' }, 'Paused: continues by itself when the model can be reached'],
    ['a turn waiting for a sign-in', { kind: 'waits_network', why: 'credentials' }, 'Paused: continues by itself once the model sign-in works'],
    ['a model not reached, no longer waited for', { kind: 'stopped_early', why: 'error', code: 'MODEL_REGION_BLOCKED', offerContinue: false },
      "Stopped before finishing: the model can't be reached from this network"],
    ['a restart', { kind: 'stopped_early', why: 'restarted', offerContinue: true }, 'Stopped before finishing: SwarmAI restarted'],
    ['a Stop', { kind: 'stopped_early', why: 'you', offerContinue: true }, 'Stopped before finishing: you stopped it'],
    ['a known error', { kind: 'stopped_early', why: 'error', code: 'AGENT_TIMEOUT', offerContinue: true },
      'Stopped before finishing: the AI took too long to answer'],
    ['another error', { kind: 'stopped_early', why: 'error', code: 'constructor', offerContinue: true }, 'Stopped before finishing: an error ended it'],
  ])('%s', (_n, state, want) => {
    both(task(state));
    // the background part names its things after the count (see below)
    expect(words()).toBe(state.kind === 'background' ? want.split(':')[0] : want);
    expect(mark()?.getAttribute('aria-label')).toBe(want);
    expect(mark()?.getAttribute('data-task-mark')).toBe(line().dataset.state);
  });

  it('finished: said on the line, no mark on the tab', () => {
    both(task({ kind: 'finished' }));
    expect(words()).toBe('Finished');
    expect(mark()).toBeNull();
  });

  it('something left: the line says how many, the tab the first of them; an open circle, no alarm, nothing to click', () => {
    both(task({ kind: 'left', items: ['Push the branch: waits for you', 'The nightly run'] }));
    expect(words()).toBe('2 still open');
    expect(mark()?.getAttribute('aria-label')).toBe('2 still open: Push the branch');
    expect(line().firstElementChild?.className).toContain('--color-text-muted');
    expect(line().textContent).not.toContain('check');
    expect(line().querySelectorAll('svg circle')).toHaveLength(1);
    expect(within(line()).queryAllByRole('button')).toEqual([]);
    cleanup();
    both(task({ kind: 'left', items: [`Push ${'x'.repeat(300)}`] }));
    expect(words()).toBe('1 still open');
    expect(mark()!.getAttribute('aria-label')!.length).toBeLessThan(160);
  });

  it('running and none: the line keeps its height and says nothing', () => {
    const { unmount } = both(task({ kind: 'running' }));
    expect(words()).toBe('');
    expect(line().firstElementChild?.className).toContain('h-6');
    expect(mark()?.getAttribute('data-task-mark')).toBe('running');
    unmount();
    both(undefined);
    expect([words(), mark()]).toEqual(['', null]);
    expect(line().firstElementChild?.className).toContain('h-6');
  });

  it('a wait on a run: the tab\'s runs mark is the amber sign', () => {
    both(task({ kind: 'waits_for_you', what: RUN }, { runs: { runs: 1, live: 1, waits: true } }));
    expect(words()).toBe('Waiting for you: Port the tests');
    expect(mark()).toBeNull();
    expect(screen.getByTestId('tab-runs-mark').dataset.waits).toBe('true');
  });

  it('in Chinese', async () => {
    await i18n.changeLanguage('zh');
    both(task({ kind: 'background', items: [AGENT, CMD] }));
    expect(words()).toBe('2 个在后台');
    expect(mark()?.getAttribute('aria-label')).toBe('2 个在后台：Review the parser、Build the app');
    cleanup();
    both(task({ kind: 'left', items: ['推送分支：等你'] }));
    expect(words()).toBe('1 项待跟进');
    expect(mark()?.getAttribute('aria-label')).toBe('1 项待跟进：推送分支');
  });

  it('amber only for a wait; the fixed running colour for work that goes on, never the accent', () => {
    const cls = () => line().firstElementChild!.className;
    const { unmount } = both(task({ kind: 'waits_for_you', what: { type: 'question', id: 'q', title: 'x' } }));
    expect(cls()).toContain('--color-status-warning');
    unmount();
    const bg = both(task({ kind: 'background', items: [AGENT] }));
    expect(screen.getByTestId('background-work').className).toContain('--color-status-running');
    expect(line().innerHTML + mark()!.outerHTML).not.toContain('--color-primary');
    bg.unmount();
    both(task({ kind: 'finished' }));
    expect(cls()).toContain('--color-text-muted');
  });
});

describe('what the line offers', () => {
  const failed = (...content: unknown[]): Message => ({ id: 'a', role: 'assistant', timestamp: '', content: content as ContentBlock[] });
  const facts = (m: Message): TaskFacts => ({ running: false, queued: false, prompt: null, lastTurn: readLastTurn([m]),
    work: { source: 'known', items: [] }, runs: { source: 'known', live: [], waiting: null } });

  it.each([['a plain error', undefined, 1], ['an error with its own fix', 'RATE_LIMIT_EXCEEDED', 0]] as const)(
    '%s with its card on screen: the line adds no second button', (_n, code, inCard) => {
      const m = failed({ type: 'turn_outcome', ended: 'error', message: 'It broke', code });
      render(<><ChatErrorMessage error={{ message: 'It broke', code }} onContinue={vi.fn()} reloaded />
        <TaskStateLine task={task(deriveTaskState(facts(m)))} canSend onContinue={vi.fn()} onStopBackground={vi.fn(async () => true)} /></>);
      expect(line().dataset.state).toBe('stopped_early');
      expect(screen.queryAllByRole('button', { name: /continue/i })).toHaveLength(inCard);
    });

  it('a stopped turn with no card: Continue, once, and not while nothing can be sent', () => {
    const go = vi.fn();
    const m = failed({ type: 'text', text: 'x' }, { type: 'turn_stop', calls: [], agents: [] }, { type: 'turn_outcome', ended: 'none' });
    const { unmount } = both(task(deriveTaskState(facts(m))), { onContinue: go });
    fireEvent.click(screen.getByRole('button', { name: 'Continue' }));
    expect(go).toHaveBeenCalledTimes(1);
    unmount();
    both(task(deriveTaskState(facts(m))), { canSend: false });
    expect(screen.queryByRole('button', { name: 'Continue' })).toBeNull();
  });

  it('a name goes to its thing; a command has no place to go', () => {
    const got: unknown[] = [];
    const on = (e: Event) => got.push([e.type, (e as CustomEvent).detail]);
    const events = [OPEN_CANVAS_RUNS_EVENT, FOCUS_AGENT_EVENT, FOCUS_PROMPT_EVENT];
    events.forEach((x) => window.addEventListener(x, on));
    try {
      const { unmount } = both(task({ kind: 'background', items: [AGENT, RUN] }));
      screen.getAllByTestId('task-state-link').forEach((b) => fireEvent.click(b));
      unmount();
      const q = both(task({ kind: 'waits_for_you', what: { type: 'question', id: 'q1', title: 'Which?' } }));
      fireEvent.click(screen.getByTestId('task-state-link'));
      q.unmount();
      const w = both(task({ kind: 'waits_for_you', what: RUN }));
      fireEvent.click(screen.getByTestId('task-state-link'));
      w.unmount();
      both(task({ kind: 'background', items: [CMD] }));
      expect(screen.queryByTestId('task-state-link')).toBeNull();
    } finally { events.forEach((x) => window.removeEventListener(x, on)); }
    expect(got).toEqual([
      [FOCUS_AGENT_EVENT, { toolUseId: 'toolu_a', sessionId: 's1' }],
      [OPEN_CANVAS_RUNS_EVENT, { tabId: 'A', sessionId: 's1' }],
      [FOCUS_PROMPT_EVENT, { promptId: 'q1', sessionId: 's1' }],
      [OPEN_CANVAS_RUNS_EVENT, { tabId: 'A', sessionId: 's1' }],
    ]);
  });

  it('silent while a notice of the tab says the same, back once it is gone', () => {
    both(task({ kind: 'waits_for_you', what: { type: 'question', id: 'q', title: 'Which?' } }));
    act(() => { tabNoticeStore.post({ id: 'A', sessionId: 's1' }, 's1', { id: 'other', severity: 'info', message: 'x' }); });
    expect(words()).toContain('Which?');
    act(() => { tabNoticeStore.post({ id: 'A', sessionId: 's1' }, 's1', { id: 'ask', severity: 'info', message: 'x', says: 'waits_for_you' }); });
    expect(words()).toBe('');
    act(() => { tabNoticeStore.dismiss('A', 'ask'); });
    expect(words()).toContain('Which?');
  });
});

describe('what goes on in the background', () => {
  const MIN = 60_000;
  const agent = { ...AGENT, startedAt: 0 };
  const shown = () => line().textContent!.replace('expand_less', '').replace('expand_more', '');
  beforeEach(() => { vi.useFakeTimers({ now: 3 * MIN + 12_000 }); backgroundAgentsStore.reset(); });
  afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks(); });

  it('is said while a turn runs, in the same words as after it, and its time goes on', () => {
    const { unmount } = both(task({ kind: 'running' }, { background: [agent, CMD] }));
    const during = shown();
    expect(during).toBe('2 in background·Review the parser3 min 12 s·Build the app');
    expect(line().dataset.state).toBe('background');
    act(() => { vi.advanceTimersByTime(3000); });
    expect(screen.getByTestId('background-time').textContent).toBe('3 min 15 s');
    unmount();
    vi.setSystemTime(3 * MIN + 12_000);
    both(task({ kind: 'background', items: [agent, CMD] }));
    expect(shown()).toBe(during);
  });

  it('next to a question or a finished-looking state: the state first, then how many', () => {
    both(task({ kind: 'waits_for_you', what: { type: 'question', id: 'q', title: 'Which way?' } }, { background: [agent] }));
    expect(shown()).toBe('?Waiting for you: Which way?·1 in background');
  });

  it('Hive runs are called that, in Chinese too', async () => {
    both(task({ kind: 'running' }, { background: [RUN] }));
    expect(shown()).toBe('1 Hive run·Port the tests');
    await act(async () => { await i18n.changeLanguage('zh'); });
    expect(shown()).toBe('1 个 Hive run·Port the tests');
  });

  it('the list opens on a click, over the transcript, and Escape or a press outside closes it', () => {
    both(task({ kind: 'running' }, { background: [agent, CMD, RUN] }));
    const height = line().firstElementChild!.className;
    expect(screen.queryByTestId('background-list')).toBeNull();
    fireEvent.click(screen.getByTestId('background-count'));
    expect(screen.getAllByTestId('background-row')).toHaveLength(3);
    expect(screen.getByTestId('background-list').className).toContain('absolute');
    expect(line().firstElementChild!.className).toBe(height);
    const stopTurn = vi.fn();
    window.addEventListener('keydown', stopTurn);
    fireEvent.keyDown(document.body, { key: 'Escape' });
    window.removeEventListener('keydown', stopTurn);
    expect(screen.queryByTestId('background-list')).toBeNull();
    expect(stopTurn).not.toHaveBeenCalled();                 // it closed the list, not the reply
    fireEvent.click(screen.getByTestId('background-toggle'));
    fireEvent.pointerDown(document.body);
    expect(screen.queryByTestId('background-list')).toBeNull();
  });

  it('one is stopped alone, by its task id, while the turn runs; a refused stop says so and can be tried again', async () => {
    backgroundAgentsStore.apply('s1', [{ toolUseId: 'toolu_a', description: 'Review', status: 'running', lastTool: 'Read', taskId: 'task-a' }]);
    const stop = vi.spyOn(chatService, 'stopTask').mockResolvedValueOnce({ status: 'refused' }).mockResolvedValue({ status: 'stopped' });
    const onStop = vi.fn(async () => true);
    both(task({ kind: 'running' }, { background: [agent, CMD, RUN] }), { onStop });
    fireEvent.click(screen.getByTestId('background-count'));
    const [first, second, third] = screen.getAllByTestId('background-row');
    expect(first.textContent).toContain('Read');
    await act(async () => { fireEvent.click(within(first).getByTestId('background-stop')); });
    expect(within(first).getByTestId('background-stop').textContent).toBe('Not stopped, try again');
    await act(async () => { fireEvent.click(within(first).getByTestId('background-stop')); });
    expect(within(first).getByTestId('background-stop').textContent).toBe('Stopping…');
    await act(async () => { fireEvent.click(within(second).getByTestId('background-stop')); });
    expect(stop.mock.calls).toEqual([['s1', 'task-a'], ['s1', 'task-a'], ['s1', 't1']]);
    expect(within(third).queryByTestId('background-stop')).toBeNull();      // a Hive run is stopped from its card
    expect(onStop).not.toHaveBeenCalled();
    expect(screen.queryByTestId('background-agents-stop')).toBeNull();
  });

  it('with no turn, several agents can be stopped at once; one with no known id goes with them, and says when it did not take', async () => {
    const onStop = vi.fn(async () => false);
    const two = [agent, { ...AGENT, id: 'toolu_b', title: 'Second' }];
    both(task({ kind: 'background', items: two }), { onStop });
    fireEvent.click(screen.getByTestId('background-count'));
    fireEvent.click(screen.getByTestId('background-agents-stop'));
    await act(async () => { fireEvent.click(screen.getAllByTestId('background-stop')[0]); });
    expect(screen.getAllByTestId('background-stop')[0].textContent).toBe('Not stopped, try again');
    expect(onStop.mock.calls).toEqual([['A'], ['A']]);
  });

  it('Show goes to its row and closes the list', () => {
    const got: unknown[] = [];
    const on = (e: Event) => got.push((e as CustomEvent).detail);
    window.addEventListener(FOCUS_AGENT_EVENT, on);
    both(task({ kind: 'running' }, { background: [agent] }));
    fireEvent.click(screen.getByTestId('background-count'));
    fireEvent.click(screen.getByTestId('background-show'));
    window.removeEventListener(FOCUS_AGENT_EVENT, on);
    expect(got).toEqual([{ toolUseId: 'toolu_a', sessionId: 's1' }]);
    expect(screen.queryByTestId('background-list')).toBeNull();
  });
});
