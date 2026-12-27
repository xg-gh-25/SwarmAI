import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ChatHeader } from './ChatHeader';
import { HealthContext, type HealthContextValue } from '../../../contexts/HealthContext';
import type { OpenTab } from '../types';
import type { TaskState } from '../taskState';
import type { TabTaskState } from '../useTaskStates';
import { PLACES } from '../../../components/layout/navTable';
import { BACK_TO_CHAT_EVENT } from '../../../components/layout/useExclusiveOverlay';
import { GO_CHATS_EVENT } from '../../../stores/mainPlaceStore';

// asks the backend; its own test is ../shortTitle.test.tsx
vi.mock('../shortTitle', () => ({ useShortTitle: () => null }));

// ChatHeader uses useTranslation (tail "+" labels, health warnings, the outputs pill's
// plural). react-i18next is not mocked: the app's i18n (test-setup) renders the real
// English text, plurals and interpolation included.


/**
 * ChatHeader — the 🔔 Alerts "Needs You" pill was RELOCATED to the left-sidebar
 * top slot (run_2bdc68ad). ChatHeader must no longer render it, and its props
 * interface no longer accepts the attention wiring (tsc enforces the latter —
 * the render assertions here enforce the former).
 */
function makeHealth(status: HealthContextValue['health']['status']): HealthContextValue {
  return {
    health: { status } as HealthContextValue['health'],
    triggerHealthCheck: vi.fn(),
  };
}

function renderHeader(
  healthStatus: HealthContextValue['health']['status'] = 'connected',
  extra: { outputCount?: number; lastSeenOutputCount?: number; canvasOpen?: boolean; onOpenCanvas?: () => void } = {},
) {
  const tabs: OpenTab[] = [
    { id: 'tab-0', title: 'One', agentId: 'a1', isNew: false },
  ];
  return render(
    <HealthContext.Provider value={makeHealth(healthStatus)}>
      <ChatHeader
        openTabs={tabs}
        activeTabId="tab-0"
        onTabSelect={vi.fn()}
        onTabClose={vi.fn()}
        onNewSession={vi.fn()}
        outputCount={extra.outputCount}
        lastSeenOutputCount={extra.lastSeenOutputCount}
        canvasOpen={extra.canvasOpen}
        onOpenCanvas={extra.onOpenCanvas}
      />
    </HealthContext.Provider>,
  );
}

describe('ChatHeader — Alerts pill relocated to sidebar (run_2bdc68ad)', () => {
  it('does NOT render the 🔔 "Needs You" Alerts pill (moved to left sidebar)', () => {
    renderHeader();
    expect(screen.queryByText('Needs You')).toBeNull();
    expect(screen.queryByRole('button', { name: /Alerts/i })).toBeNull();
  });

  it('still renders the tab strip with the tail "+" new-session button', () => {
    renderHeader();
    // The tablist (tabs) + the tail "+" (New Session) both present.
    expect(screen.getByRole('tablist')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /New Session/i })).toBeInTheDocument();
  });

  it('keeps the health warning in the right cluster when disconnected', () => {
    renderHeader('disconnected');
    expect(screen.getByLabelText(/SwarmAI offline/i)).toBeInTheDocument();
  });

  // L1: the pill is coloured by theme variables (readable in light and dark), offline
  // in the error tone, starting / reconnecting in the warning tone.
  it.each([
    ['disconnected', /SwarmAI offline/i, '--color-status-error'],
    ['initializing', /Starting up/i, '--color-status-warning'],
    ['degraded', /Reconnecting/i, '--color-status-warning'],
  ] as const)('the %s pill uses its theme tone', (status, label, tone) => {
    renderHeader(status);
    const pill = screen.getByLabelText(label);
    expect(pill.className).toContain(`var(${tone})`);
    expect(pill.querySelector('span')!.className).toContain(`bg-[var(${tone})]`);
  });
});

describe('ChatHeader — Canvas outputs pill (run_9e42c066)', () => {
  it('shows the "N outputs" pill when outputCount>0 AND Canvas is CLOSED', () => {
    renderHeader('connected', { outputCount: 3, canvasOpen: false });
    const pill = screen.getByTestId('chat-header-outputs-pill');
    expect(pill).toBeInTheDocument();
    expect(pill).toHaveTextContent('3 outputs');
  });

  it('does NOT show the pill when Canvas is OPEN (rail is already visible)', () => {
    renderHeader('connected', { outputCount: 3, canvasOpen: true });
    expect(screen.queryByTestId('chat-header-outputs-pill')).toBeNull();
  });

  it('does NOT show the pill when there are zero outputs', () => {
    renderHeader('connected', { outputCount: 0, canvasOpen: false });
    expect(screen.queryByTestId('chat-header-outputs-pill')).toBeNull();
  });

  it('singularizes the label for exactly one output', () => {
    renderHeader('connected', { outputCount: 1, canvasOpen: false });
    expect(screen.getByTestId('chat-header-outputs-pill')).toHaveTextContent('1 output');
  });

  it('clicking the pill invokes onOpenCanvas (opens Canvas in-band)', () => {
    const onOpenCanvas = vi.fn();
    renderHeader('connected', { outputCount: 2, canvasOpen: false, onOpenCanvas });
    screen.getByTestId('chat-header-outputs-pill').click();
    expect(onOpenCanvas).toHaveBeenCalledTimes(1);
  });
});

describe('ChatHeader — pill respects lastSeenOutputCount (run_9dd59523, no nagging)', () => {
  it('HIDES the pill when all outputs have been seen (outputCount == lastSeen)', () => {
    renderHeader('connected', { outputCount: 3, lastSeenOutputCount: 3, canvasOpen: false });
    expect(screen.queryByTestId('chat-header-outputs-pill')).toBeNull();
  });

  it('SHOWS the pill only for NEW outputs beyond what was seen (outputCount > lastSeen)', () => {
    renderHeader('connected', { outputCount: 5, lastSeenOutputCount: 3, canvasOpen: false });
    expect(screen.getByTestId('chat-header-outputs-pill')).toBeInTheDocument();
  });

  it('defaults lastSeen to 0 (an older caller not passing it) → pill still shows for any output', () => {
    renderHeader('connected', { outputCount: 2, canvasOpen: false });
    expect(screen.getByTestId('chat-header-outputs-pill')).toBeInTheDocument();
  });
});

describe('ChatHeader — Swarm Out and an open page take the row, in their own colour', () => {
  const HIVE = 'hive-session:9db44de7-b39e-4a35-b739-85b656a04264';
  const tabs: OpenTab[] = [
    { id: 'tab-0', title: 'One', agentId: 'a1', isNew: false, sessionId: 's0' },
    { id: 'swarm-out', title: 'Swarm Out', agentId: 'a1', isNew: true },
    { id: 'tab-1', title: 'Two', agentId: 'a1', isNew: false, sessionId: 's1' },
  ];
  const hiveTab: OpenTab = { id: HIVE, title: 'E2E run · demo', agentId: 'a1', isNew: false };
  function show(activeTabId: string, over: Partial<Parameters<typeof ChatHeader>[0]> = {}) {
    const onTabSelect = vi.fn();
    render(
      <HealthContext.Provider value={makeHealth('connected')}>
        <ChatHeader openTabs={tabs} activeTabId={activeTabId} onTabSelect={onTabSelect}
          onTabClose={vi.fn()} onNewSession={vi.fn()} outputCount={1} {...over} />
      </HealthContext.Provider>,
    );
    return onTabSelect;
  }
  const heard = (event: string, act: () => void) => {
    const on = vi.fn();
    window.addEventListener(event, on);
    act();
    window.removeEventListener(event, on);
    return on.mock.calls.length;
  };

  it('the strip holds the person\'s own chats, never Swarm Out', () => {
    show('tab-0');
    const strip = screen.getByRole('tablist', { name: 'Session tabs' });
    expect(strip.textContent).toContain('One');
    expect(strip.textContent).toContain('Two');
    expect(strip.textContent).not.toContain('Swarm Out');
    expect(screen.getByTestId('chat-bar')).toBeInTheDocument();
  });

  it('on Swarm Out the bar replaces the strip, with the way back to the chats', () => {
    show('swarm-out');
    expect(screen.queryByRole('tablist', { name: 'Session tabs' })).toBeNull();
    const bar = screen.getByTestId('swarm-out-bar');
    expect(bar.querySelector('h1')!.textContent).toContain('Swarm Out');
    expect(heard(GO_CHATS_EVENT, () => screen.getByTestId('back-to-chats').click())).toBe(1);
  });

  it('the way back says how many chats work and how many wait on the person', () => {
    const state = (tabId: string, s: TaskState): TabTaskState => ({ tabId, sessionId: tabId, title: tabId, state: s, enteredAt: 1, runs: null });
    show('swarm-out', { taskStates: {
      'tab-0': state('tab-0', { kind: 'running' } as TaskState),
      'tab-1': state('tab-1', { kind: 'waits_for_you', what: { type: 'question' } } as unknown as TaskState) } });
    expect(screen.getByTestId('back-working').textContent).toBe('1');
    expect(screen.getByTestId('back-waiting').textContent).toContain('1');
  });

  it('a Hive session is Swarm Out\'s child: its tab is in that bar, beside the way back to Swarm Out', () => {
    const onTabSelect = show(HIVE, { openTabs: [...tabs, hiveTab] });
    expect(screen.queryByRole('tablist', { name: 'Session tabs' })).toBeNull();
    expect(screen.getByTestId('hive-tab-icon').textContent).toBe('cloud');
    expect(screen.getByRole('tab').getAttribute('title')).toContain('Swarm Out');
    screen.getByTestId('back-to-swarm-out').click();
    expect(onTabSelect).toHaveBeenCalledWith('swarm-out');
  });

  it('an open page puts its name in the bar; the name goes to the first view of the place', () => {
    const onPageHome = vi.fn();
    show('tab-0', { page: 'brain', onPageHome });
    const bar = screen.getByTestId('page-bar');
    expect(bar.style.getPropertyValue('--bar-tint')).toBe(PLACES.brain.tint);
    expect(screen.getByTestId('page-title').textContent).toContain('Brain');
    expect(screen.queryByRole('tablist', { name: 'Session tabs' })).toBeNull();
    expect(screen.queryByTestId('chat-header-outputs-pill')).toBeNull();   // the chat's own, not the page's
    screen.getByTestId('page-home').click();
    expect(onPageHome).toHaveBeenCalledTimes(1);
  });

  it('the way back from a page closes the page and shows the chats', () => {
    show('tab-0', { page: 'needs-you' });
    expect(heard(BACK_TO_CHAT_EVENT, () => screen.getByTestId('back-to-chats').click())).toBe(1);
    expect(heard(GO_CHATS_EVENT, () => screen.getByTestId('back-to-chats').click())).toBe(1);
  });
});
