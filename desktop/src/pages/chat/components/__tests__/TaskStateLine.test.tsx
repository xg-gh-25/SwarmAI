/**
 * The line above the chat input and the tab header's mark, from one task state.
 *
 * Questions: does each state say its words on the line and carry the same sentence on the
 * tab; is Continue on screen exactly once for a failed turn; does a name go to its thing;
 * is the line silent (its height kept) where a notice says the same or nothing is known;
 * are the colours the ones the states have.
 */
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import i18n from '../../../../i18n';
import type { ContentBlock, Message } from '../../../../types';
import { tabNoticeStore } from '../../../../stores/tabNoticeStore';
import { OPEN_CANVAS_RUNS_EVENT } from '../../../../utils/canvasRuns';
import { FOCUS_AGENT_EVENT, FOCUS_PROMPT_EVENT } from '../../agentFocus';
import { deriveTaskState, readLastTurn, type TaskFacts, type TaskState } from '../../taskState';
import type { TabTaskState } from '../../useTaskStates';
import { SessionTab } from '../SessionTab';
import { TaskStateLine } from '../TaskStateLine';

vi.mock('../../../../contexts/HealthContext', () => ({ useHealth: () => ({ health: { status: 'connected' }, triggerHealthCheck: vi.fn() }) }));
import { ChatErrorMessage } from '../../../../components/chat/ChatErrorMessage';

const task = (state: TaskState, over: Partial<TabTaskState> = {}): TabTaskState =>
  ({ tabId: 'A', sessionId: 's1', title: 'Work', state, enteredAt: 1, runs: null, ...over });
const both = (t: TabTaskState | undefined, over: { canSend?: boolean; onContinue?: () => void; onStop?: (id: string) => void } = {}) => render(
  <>
    <SessionTab tab={{ id: 'A', title: 'Work', agentId: 'a', isNew: false, sessionId: 's1' }} isActive onSelect={vi.fn()} onClose={vi.fn()} task={t} />
    <TaskStateLine task={t} canSend={over.canSend ?? true} onContinue={over.onContinue ?? vi.fn()} onStopBackground={over.onStop ?? vi.fn()} />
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
    ['work that goes on', { kind: 'background', items: [AGENT, CMD, RUN] }, 'Turn ended, 3 still running: Review the parser, Build the app'],
    ['work with no name', { kind: 'background', items: [{ ...CMD, title: '' }] }, 'Turn ended, 1 still running'],
    ['a turn waiting for the network', { kind: 'waits_network', why: 'network' }, 'Paused: continues by itself when the model can be reached'],
    ['a turn waiting for a sign-in', { kind: 'waits_network', why: 'credentials' }, 'Paused: continues by itself once the model sign-in works'],
    ['a model not reached, no longer waited for', { kind: 'stopped_early', why: 'error', code: 'MODEL_REGION_BLOCKED', offerContinue: false },
      "Stopped before finishing: the model can't be reached from this network"],
    ['one thing left', { kind: 'left', items: ['Push the branch: waits for you'] }, 'Turn ended, 1 thing left: Push the branch: waits for you'],
    ['more left', { kind: 'left', items: ['Push the branch', 'The nightly run'] }, 'Turn ended, 2 things left: Push the branch'],
    ['a restart', { kind: 'stopped_early', why: 'restarted', offerContinue: true }, 'Stopped before finishing: SwarmAI restarted'],
    ['a Stop', { kind: 'stopped_early', why: 'you', offerContinue: true }, 'Stopped before finishing: you stopped it'],
    ['a known error', { kind: 'stopped_early', why: 'error', code: 'AGENT_TIMEOUT', offerContinue: true },
      'Stopped before finishing: the AI took too long to answer'],
    ['another error', { kind: 'stopped_early', why: 'error', code: 'constructor', offerContinue: true }, 'Stopped before finishing: an error ended it'],
  ])('%s', (_n, state, want) => {
    both(task(state));
    expect(words()).toBe(want);
    expect(mark()?.getAttribute('aria-label')).toBe(want);
    expect(mark()?.getAttribute('data-task-mark')).toBe(line().dataset.state);
  });

  it('finished: said on the line, no mark on the tab', () => {
    both(task({ kind: 'finished' }));
    expect(words()).toBe('Finished');
    expect(mark()).toBeNull();
  });

  it('something left: muted, no check mark, nothing to click, the whole line on hover', () => {
    both(task({ kind: 'left', items: ['Push the branch', 'The nightly run'] }));
    expect(line().firstElementChild?.className).toContain('--color-text-muted');
    expect(line().textContent).not.toContain('check');
    expect(within(line()).queryAllByRole('button')).toEqual([]);
    expect(within(line()).getByTitle('Push the branch')).toBeTruthy();
    cleanup();
    const long = `Push ${'x'.repeat(300)}`;      // said short, whole on hover
    both(task({ kind: 'left', items: [long] }));
    expect(within(line()).getByTitle(long).textContent).toHaveLength(120);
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
    expect(words()).toBe('本轮已结束，还有 2 项在运行：Review the parser、Build the app');
    cleanup();
    both(task({ kind: 'left', items: ['推送分支：等你'] }));
    expect(words()).toBe('本轮已结束，还有 1 项没做完：推送分支：等你');
  });

  it('amber only for a wait; the fixed running colour for work that goes on, never the accent', () => {
    const cls = () => line().firstElementChild!.className;
    const { unmount } = both(task({ kind: 'waits_for_you', what: { type: 'question', id: 'q', title: 'x' } }));
    expect(cls()).toContain('--color-status-warning');
    unmount();
    const bg = both(task({ kind: 'background', items: [AGENT] }));
    expect(cls()).toContain('--color-status-running');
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
        <TaskStateLine task={task(deriveTaskState(facts(m)))} canSend onContinue={vi.fn()} onStopBackground={vi.fn()} /></>);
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

  it('Stop only while an agent runs', () => {
    const onStop = vi.fn();
    const { unmount } = both(task({ kind: 'background', items: [CMD, AGENT] }), { onStop });
    fireEvent.click(screen.getByTestId('background-agents-stop'));
    expect(onStop).toHaveBeenCalledWith('A');
    unmount();
    both(task({ kind: 'background', items: [CMD, RUN] }));
    expect(screen.queryByTestId('background-agents-stop')).toBeNull();
  });

  it('a run waits while an agent runs here: its Stop and its ring stay, and Stop names the agents', () => {
    const onStop = vi.fn();
    both(task({ kind: 'waits_for_you', what: RUN, also: [AGENT] }, { runs: { runs: 1, live: 1, waits: true } }), { onStop });
    expect(screen.getByTestId('background-agents-stop').textContent).toBe('Stop agents');
    fireEvent.click(screen.getByTestId('background-agents-stop'));
    expect(onStop).toHaveBeenCalledWith('A');
    expect(mark()?.textContent).toBe('1');
  });

  it('Stop next to a Hive run names the agents: it does not stop the run', () => {
    both(task({ kind: 'background', items: [AGENT, RUN] }));
    expect(screen.getByTestId('background-agents-stop').textContent).toBe('Stop agents');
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
