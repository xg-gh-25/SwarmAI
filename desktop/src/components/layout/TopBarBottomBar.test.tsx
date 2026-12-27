/**
 * Unit tests for TopBar and BottomBar layout components.
 *
 * Testing methodology: Unit tests using Vitest + React Testing Library.
 * Verifies:
 * - TopBar renders session metadata when provided
 * - TopBar shows fallback "SwarmAI" when no session meta
 * - TopBar context usage color thresholds (>80% red, >60% yellow, ≤60% green)
 * - BottomBar renders connection status, agent name, workspace name
 * - BottomBar shows "Offline" when disconnected
 * - BottomBar keyboard hints are present
 */

import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ReactNode } from 'react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

// Mock Tauri window API
vi.mock('@tauri-apps/api/window', () => ({
  getCurrentWindow: () => ({
    startDragging: vi.fn(),
  }),
}));

// A project with a code graph exists: the bar must still not show a badge for one.
vi.mock('../../services/codeIntel', () => ({
  getCodeIntelSummary: vi.fn().mockResolvedValue({
    symbolCount: 10, edgeCount: 0, fileCount: 1, languages: {}, lastIndexedAt: null,
    indexedCommit: null, freshnessStatus: 'fresh',
  }),
  triggerReindex: vi.fn().mockResolvedValue(undefined),
}));

// Mock LayoutContext with separate session meta
vi.mock('../../contexts/LayoutContext', () => {
  const actual = vi.importActual('../../contexts/LayoutContext');
  return {
    ...actual,
    useLayout: vi.fn(),
    useSessionMeta: vi.fn(),
    LayoutProvider: ({ children }: { children: ReactNode }) => children,
    LAYOUT_CONSTANTS: { LEFT_SIDEBAR_WIDTH: 150 },
  };
});

// Mock ExplorerContext
vi.mock('../../contexts/ExplorerContext', () => ({
  ExplorerProvider: ({ children }: { children: ReactNode }) => children,
  useTreeData: () => ({ refreshTree: vi.fn() }),
}));

// Mock HealthContext — we need a real React context for Provider to work.
// vi.hoisted runs before vi.mock hoisting, so the context is available.
const { _mockHealthCtx } = vi.hoisted(() => {
  const { createContext } = require('react'); // eslint-disable-line @typescript-eslint/no-require-imports -- vi.hoisted runs before ESM imports
  return { _mockHealthCtx: createContext(undefined) };
});
vi.mock('../../contexts/HealthContext', () => ({
  HealthContext: _mockHealthCtx,
  useHealth: vi.fn(),
}));

import { useLayout, useSessionMeta } from '../../contexts/LayoutContext';
import { HealthContext } from '../../contexts/HealthContext';
import type { HealthContextValue } from '../../contexts/HealthContext';

const mockUseLayout = useLayout as ReturnType<typeof vi.fn>;
const mockUseSessionMeta = useSessionMeta as ReturnType<typeof vi.fn>;

// We import TopBar and BottomBar from ThreeColumnLayout (they're named exports)
import { TopBar } from './ThreeColumnLayout';
import { BottomBar } from './BottomBar';

// ---------- Helpers ----------

function setupMocks(overrides: {
  sessionMeta?: {
    topic?: string;
    contextPct?: number | null;
    fileCount?: number;
    agentName?: string;
  } | null;
} = {}) {
  mockUseLayout.mockReturnValue({
    selectedWorkspaceScope: 'all',
    setSelectedWorkspaceScope: vi.fn(),
  });

  const meta = overrides.sessionMeta === undefined
    ? null
    : overrides.sessionMeta === null
      ? null
      : {
          topic: overrides.sessionMeta.topic ?? 'Test Session',
          contextPct: 'contextPct' in overrides.sessionMeta ? overrides.sessionMeta.contextPct : 45,
          fileCount: overrides.sessionMeta.fileCount ?? 3,
          agentName: overrides.sessionMeta.agentName ?? 'SwarmAI',
        };

  mockUseSessionMeta.mockReturnValue({
    activeSessionMeta: meta,
    setActiveSessionMeta: vi.fn(),
  });
}

// ---------- TopBar Tests ----------

describe('TopBar', () => {
  function renderTopBar(onOpenUsage?: () => void) {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    return render(
      <QueryClientProvider client={qc}>
        <TopBar onOpenUsage={onOpenUsage} />
      </QueryClientProvider>,
    );
  }

  it('renders token usage labels', () => {
    setupMocks({ sessionMeta: null });
    renderTopBar();
    expect(screen.getByText('Today')).toBeDefined();
    expect(screen.getByText('Total')).toBeDefined();
  });

  it('shows the billed tokens with the cost, and each kind of token on hover', async () => {
    setupMocks({ sessionMeta: null });
    const api = (await import('../../services/api')).default;
    const get = vi.spyOn(api, 'get').mockResolvedValue({ data: {
      today_tokens_m: 2055.2, total_tokens_m: 9300.4, today_cost_usd: 839.49, total_cost_usd: 3412.5,
      today: { input: 58_070, output: 4_263_272, cache_read: 2_035_598_058, cache_write: 15_459_384, cache_hit_rate: 0.9924 },
      total: { input: 1, output: 2, cache_read: 3, cache_write: 4, cache_hit_rate: 0.375 },
    } } as never);
    renderTopBar();
    const bar = await screen.findByRole('button', { name: /Token usage/ });
    await vi.waitFor(() => expect(bar.textContent).toContain('$839.49'));
    expect(bar.textContent).toContain('2.1B');
    expect(bar.getAttribute('title')).toBe('Today: $839.49\n  input 58.1K · output 4.3M · cache read 2.04B · cache write 15.5M · cache hit 99%'
      + '\nTotal: $3,412.50\n  input 1 · output 2 · cache read 3 · cache write 4 · cache hit 38%'
      + '\n\nClick: the usage view');
    get.mockRestore();
  });

  it('a click on the token figures opens the usage view', async () => {
    setupMocks({ sessionMeta: null });
    const open = vi.fn();
    renderTopBar(open);
    (await screen.findByTestId('top-bar-usage')).click();
    expect(open).toHaveBeenCalledTimes(1);
  });

  it('does not render context ring (moved to ChatInput)', () => {
    setupMocks({ sessionMeta: { contextPct: 72 } });
    renderTopBar();
    // No SVG ring in TopBar anymore
    const bar = screen.getByTestId('top-bar');
    expect(bar.querySelector('svg')).toBeNull();
  });

  it('has data-tauri-drag-region for window dragging', () => {
    setupMocks({ sessionMeta: null });
    renderTopBar();
    const bar = screen.getByTestId('top-bar');
    expect(bar.getAttribute('data-tauri-drag-region')).toBeDefined();
  });
});

// ---------- BottomBar Tests ----------

function renderBottomBarWithHealth(
  connected: boolean | 'connected' | 'disconnected' | 'degraded' | 'initializing',
) {
  setupMocks({ sessionMeta: { agentName: 'Swarm' } });
  const status =
    connected === true ? 'connected' : connected === false ? 'disconnected' : connected;
  const healthValue: HealthContextValue = {
    health: {
      status,
      lastCheckedAt: Date.now(),
      consecutiveFailures: status === 'connected' ? 0 : 3,
    },
    triggerHealthCheck: vi.fn(),
  };
  return render(
    <HealthContext.Provider value={healthValue}>
      <BottomBar />
    </HealthContext.Provider>
  );
}

describe('BottomBar', () => {
  it('shows "Connected" when health status is connected', () => {
    renderBottomBarWithHealth(true);
    expect(screen.getByText('Connected')).toBeDefined();
  });

  it('shows "Offline" when health status is disconnected', () => {
    renderBottomBarWithHealth(false);
    expect(screen.getByText('Offline')).toBeDefined();
  });

  it('shows "Starting", not "Offline", while the backend is initializing', () => {
    renderBottomBarWithHealth('initializing');
    expect(screen.getByText('Starting')).toBeDefined();
    expect(screen.queryByText('Offline')).toBeNull();
  });

  it('shows "Reconnecting" while degraded (alive but stalled)', () => {
    renderBottomBarWithHealth('degraded');
    expect(screen.getByText('Reconnecting')).toBeDefined();
  });

  it('renders agent name from session meta', () => {
    renderBottomBarWithHealth(true);
    expect(screen.getByText('Swarm')).toBeDefined();
  });

  it('renders workspace name "SwarmWS"', () => {
    renderBottomBarWithHealth(true);
    expect(screen.getByText('SwarmWS')).toBeDefined();
  });

  it('shows no code-intel badge: the status lives on each brain in Brain Hub', async () => {
    renderBottomBarWithHealth(true);
    await new Promise((r) => setTimeout(r, 0));   // let a summary fetch, if any, land
    expect(screen.queryByTestId('code-intel-indicator')).toBeNull();
  });

  it('renders keyboard shortcut hints', () => {
    renderBottomBarWithHealth(true);
    expect(screen.getByText('send')).toBeDefined();
    expect(screen.getByText('newline')).toBeDefined();
    expect(screen.getByText('tab')).toBeDefined();
  });

  it('says the message box keys only while there is a message box', () => {
    setupMocks({ sessionMeta: null });
    render(<BottomBar composer={false} />);
    expect(screen.queryByText('send')).toBeNull();
    expect(screen.queryByText('newline')).toBeNull();
    expect(screen.getByText('tab')).toBeDefined();
  });

  it('falls back to "Swarm" when no session meta', () => {
    setupMocks({ sessionMeta: null });
    render(<BottomBar />);
    expect(screen.getByText('Swarm')).toBeDefined();
  });

  it('has data-testid for targeting', () => {
    setupMocks({ sessionMeta: null });
    render(<BottomBar />);
    expect(screen.getByTestId('bottom-bar')).toBeDefined();
  });
});
