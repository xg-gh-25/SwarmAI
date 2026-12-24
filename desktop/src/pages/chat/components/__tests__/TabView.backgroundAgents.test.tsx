/**
 * TabView background agents line (stores/backgroundAgentsStore).
 *
 * What is tested (real TabView, MessageBubble mocked): while the daemon reports a
 * background agent running for the tab's session and a turn streams, one line says how
 * many (once the turn ended, the task state above the input says so: TaskStateLine); it
 * goes when they end; another session's agents do not show; a click brings the first
 * running agent's row into view; a click on that line above the input brings an open
 * prompt or an agent's row into view and keeps it there; and the bee keeps flying while they run with no turn streaming (the tab never looks finished);
 * while one runs the last answer is told to hold its ending (waitingOnAgents).
 */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, cleanup, fireEvent, act } from '@testing-library/react';
import { messageStoreRegistry } from '../../../../stores/MessageStore';
import { backgroundAgentsStore } from '../../../../stores/backgroundAgentsStore';
import { afterActivation } from './scrollTestUtils';
import type { Message } from '../../../../types';

import { FOCUS_AGENT_EVENT, focusPrompt } from '../../agentFocus';

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (k: string, d?: unknown, o?: { count?: number }) =>
    (typeof d === 'string' ? d.replace('{{count}}', String(o?.count ?? '')) : k) }),
}));
vi.mock('../MessageBubble', () => ({
  MessageBubble: ({ message, waitingOnAgents }: { message: Message; waitingOnAgents?: boolean }) => (
    <div data-testid={`bubble-${message.id}`} data-waiting={String(!!waitingOnAgents)}>
      <div data-agent-id="ag1">agent row</div><div data-prompt-id="q1">question</div></div>),
}));
vi.mock('../WelcomeScreen', () => ({ WelcomeScreen: () => <div data-testid="welcome" /> }));
vi.mock('../../../../components/chat', () => ({ ChatErrorMessage: () => <div /> }));
vi.mock('../../../../components/common', () => ({ Spinner: () => <div /> }));

import { TabView } from '../TabView';

const noop = () => {};
const props = {
  tabId: 'A', sessionId: 's1', messages: [], isActive: true, isStreaming: false,
  pendingQuestion: null, activeTabPendingQuestion: null, pendingPermissionRequestId: null,
  contextWarning: null, isWaitingForBusy: false, onCancelBusyWait: noop,
  hasMoreMessages: false, isLoadingOlderMessages: false, onLoadOlder: noop,
  onAnswerQuestion: noop, onPermissionDecision: noop, onEscalationSelect: noop,
  onCancelQueued: noop, onContinue: noop, onRetryQueueTimeout: noop,
};

describe('TabView — background agents line', () => {
  let focused: string[] = [];
  const onFocus = (event: Event) => focused.push((event as CustomEvent<{ toolUseId: string }>).detail.toolUseId);
  beforeEach(() => {
    focused = [];
    window.addEventListener(FOCUS_AGENT_EVENT, onFocus);
    messageStoreRegistry.clear();
    backgroundAgentsStore.reset();
    messageStoreRegistry.getOrCreate('A').replace([{ id: 'a1', role: 'assistant', timestamp: new Date().toISOString(), content: [] }]);
  });
  afterEach(() => {
    window.removeEventListener(FOCUS_AGENT_EVENT, onFocus);
    cleanup(); messageStoreRegistry.clear(); backgroundAgentsStore.reset();
  });

  it('shows while one runs and a turn streams, goes when either ends; click scrolls to its row', async () => {
    const { queryByTestId, rerender } = render(<TabView {...props} isStreaming />);
    await afterActivation();
    expect(queryByTestId('background-agents-line')).toBeNull();
    act(() => { backgroundAgentsStore.apply('s1', [{ toolUseId: 'ag1', description: 'Measure', status: 'running' }]); });
    const line = queryByTestId('background-agents-line')!;
    expect(line.textContent).toContain('1 background agent running');
    fireEvent.click(line.querySelector('button')!);
    expect(focused).toEqual(['ag1']);
    rerender(<TabView {...props} />);
    expect(queryByTestId('background-agents-line')).toBeNull();
    rerender(<TabView {...props} isStreaming />);
    act(() => { backgroundAgentsStore.apply('s1', [{ toolUseId: 'ag1', status: 'completed' }]); });
    expect(queryByTestId('background-agents-line')).toBeNull();
  });

  it('the last answer waits for its ending while one runs; an older one never does', async () => {
    messageStoreRegistry.getOrCreate('A').replace([
      { id: 'a0', role: 'assistant', timestamp: new Date().toISOString(), content: [{ type: 'text', text: 'old' }] },
      { id: 'u1', role: 'user', timestamp: new Date().toISOString(), content: [{ type: 'text', text: 'go' }] },
      { id: 'a1', role: 'assistant', timestamp: new Date().toISOString(), content: [{ type: 'text', text: 'started 5' }] },
    ] as Message[]);
    const { getByTestId } = render(<TabView {...props} />);
    await afterActivation();
    expect(getByTestId('bubble-a1').dataset.waiting).toBe('false');
    act(() => { backgroundAgentsStore.apply('s1', [{ toolUseId: 'ag1', status: 'running' }]); });
    expect(getByTestId('bubble-a1').dataset.waiting).toBe('true');
    expect(getByTestId('bubble-a0').dataset.waiting).toBe('false');
    act(() => { backgroundAgentsStore.apply('s1', [{ toolUseId: 'ag1', status: 'completed' }]); });
    expect(getByTestId('bubble-a1').dataset.waiting).toBe('false');
  });

  it('does not paint an empty injected placeholder before its first background-finished block', async () => {
    const store = messageStoreRegistry.getOrCreate('A');
    store.replace([
      { id: 'old', role: 'assistant', timestamp: new Date().toISOString(), content: [{ type: 'text', text: 'old' }] },
      { id: 'injected', role: 'assistant', timestamp: new Date().toISOString(), content: [], metadata: { turn_source: 'injected' } },
    ] as Message[]);
    const { queryByTestId } = render(<TabView {...props} isStreaming />);
    await afterActivation();
    expect(queryByTestId('bubble-old')).not.toBeNull();
    expect(queryByTestId('bubble-injected')).toBeNull();

    act(() => { store.updateLast((message) => ({
      ...message,
      content: [{ type: 'background_finished', agents: [{ toolUseId: 'ag1', status: 'completed' }] }],
    })); });
    await afterActivation();
    expect(queryByTestId('bubble-injected')).not.toBeNull();
  });

  it('another session’s agents do not show', async () => {
    const { queryByTestId } = render(<TabView {...props} isStreaming />);
    await afterActivation();
    act(() => { backgroundAgentsStore.apply('s2', [{ toolUseId: 'x', status: 'running' }]); });
    expect(queryByTestId('background-agents-line')).toBeNull();
  });

  it('an open prompt named above the input is brought into view, in its own session\'s tab only', async () => {
    messageStoreRegistry.getOrCreate('A').replace([{ id: 'p1', role: 'assistant', timestamp: '', content: [{ type: 'text', text: 'x' }] }] as Message[]);
    const { container } = render(<TabView {...props} />);
    await afterActivation();
    const card = container.querySelector<HTMLElement>('[data-prompt-id="q1"]')!;
    const seen = vi.fn();
    card.scrollIntoView = seen;
    act(() => focusPrompt('q1', 'another'));
    expect(seen).not.toHaveBeenCalled();
    act(() => focusPrompt('q1', 's1'));
    expect(seen).toHaveBeenCalledTimes(1);
    act(() => focusPrompt('gone', 's1'));      // no such card: the newest message
    expect(seen).toHaveBeenCalledTimes(1);
  });

  it('the bee flies while background agents run and no turn streams; it goes when they end', async () => {
    const { queryByTestId, rerender } = render(<TabView {...props} />);
    await afterActivation();
    expect(queryByTestId('background-bee')).toBeNull();
    act(() => { backgroundAgentsStore.apply('s1', [{ toolUseId: 'ag1', description: 'Measure', status: 'running' }]); });
    expect(queryByTestId('background-bee')?.querySelector('[data-testid="streaming-bee"]')).not.toBeNull();
    rerender(<TabView {...props} isStreaming />); // the turn's own bee takes over
    expect(queryByTestId('background-bee')).toBeNull();
    rerender(<TabView {...props} />);
    act(() => { backgroundAgentsStore.apply('s1', [{ toolUseId: 'ag1', status: 'completed' }]); });
    expect(queryByTestId('background-bee')).toBeNull();
  });
});
