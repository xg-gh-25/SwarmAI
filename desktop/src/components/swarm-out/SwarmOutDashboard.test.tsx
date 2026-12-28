/**
 * The Swarm Out panel's parts that are not one view's (what the views show:
 * home/__tests__/runsView.test.tsx and __tests__/Settings*.test.tsx).
 *
 * Questions: does a place say its tone and its state in words (./places, read by the honeycomb
 * and the line of machines that cannot take work); does an older answer of the shared poll never
 * overwrite a newer one; does the Settings view get the narrow layout on a narrow panel?
 */
import { describe, it, expect, vi, beforeEach, beforeAll, afterAll } from 'vitest';
import { _resetSharedPolls } from './runsPoll';
import { fireEvent, render, screen } from '@testing-library/react';
import { swarmOutService, type SwarmOutFleet, type SwarmOutRun, type SwarmOutRuns } from '../../services/swarmOut';
import { SwarmOutDashboard } from './SwarmOutDashboard';
import { placeOf } from './places';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import i18n from '../../i18n';

// These cases check the Chinese copy (locales/zh); swarmOutI18n.test.tsx checks English.
beforeAll(async () => { await i18n.changeLanguage('zh'); });
afterAll(async () => { await i18n.changeLanguage('en'); });

vi.mock('../../services/swarmOut', () => ({
  swarmOutService: { runs: vi.fn(), fleet: vi.fn(), answer: vi.fn() },
}));
const mockAccount = vi.fn();
vi.mock('../../services/pipelines', () => ({ pipelinesService: { fetchAnalytics: async () => ({ byProject: [] }) } }));
vi.mock('../../services/awsAccount', () => ({
  awsAccountService: { get: (...a: unknown[]) => mockAccount(...a), elasticStatus: () => new Promise(() => {}) },
  problemOf: (e: unknown) => ({ kind: 'error', message: String(e) }),
}));

const NOW = new Date(2026, 9, 28, 12, 0).getTime();   // local time
const ago = (h: number) => new Date(NOW - h * 3600_000).toISOString();

const run = (id: string, state: SwarmOutRun['state'], over: Partial<SwarmOutRun> = {}): SwarmOutRun => ({
  dispatch_id: id, hive_id: 'h1', hive: 'explorer', session_id: `s-${id}`, title: `task ${id}`,
  origin: 'swarm-out', sent_at: ago(1), state, state_reason: state === 'running' ? 'streaming' : 'idle', ...over,
});

const hive = (name: string, over: Partial<SwarmOutFleet['hives'][number]> = {}) => ({
  name, status: 'running', region: 'us-east-1', version: '2.3.0-hive2', instance_type: 'm7g.xlarge',
  reachable: true, streaming: 1, saturated: false, memory_percent: 60, ...over,
});

const FLEET: SwarmOutFleet = {
  running: 3,
  hives: [hive('explorer'), hive('demo', { streaming: 4, saturated: true, memory_percent: 93 }), hive('flaky', { reachable: false, streaming: null, saturated: null, memory_percent: null }),
    hive('old', { status: 'stopped', reachable: null, streaming: null, saturated: null, memory_percent: null })],
};

beforeEach(() => {
  _resetSharedPolls();   // the shared poll keeps its last answer between readers
  vi.mocked(swarmOutService.runs).mockResolvedValue({ runs: [], asks: [], errors: [] });
  vi.mocked(swarmOutService.fleet).mockResolvedValue(FLEET);
  mockAccount.mockReset();
  mockAccount.mockRejectedValue(new Error('no account page here'));
});

describe('what a place says of itself', () => {
  it('its tone and its state in words, whatever kind it is', () => {
    const t = (k: string, o?: Record<string, unknown>) => i18n.t(k, o) as string;
    expect(FLEET.hives.map((h) => placeOf(h, t))).toEqual([
      { tone: 'ok', tip: '1 个在跑 · 内存占用 60%' }, { tone: 'attention', tip: '内存吃紧 · 4 个在跑，新任务会排队' },
      { tone: 'error', tip: '连不上' }, { tone: 'unknown', tip: expect.stringContaining('要用时自动启动') }]);
  });
});

describe('the runs poll', () => {
  it('an older answer arriving after a newer one does not overwrite it', async () => {
    const { renderHook, act, waitFor } = await import('@testing-library/react');
    const { useRuns } = await import('./live');
    let resolveOld: (v: SwarmOutRuns) => void = () => {};
    vi.mocked(swarmOutService.runs)
      .mockImplementationOnce(() => new Promise((r) => { resolveOld = r; }))
      .mockResolvedValueOnce({ runs: [run('new', 'running')], asks: [], errors: [] });
    const { result } = renderHook(() => useRuns(false));
    act(() => result.current.reload());
    await waitFor(() => expect(result.current.data?.runs[0].dispatch_id).toBe('new'));
    await act(async () => { resolveOld({ runs: [run('old', 'running')], asks: [], errors: [] }); });
    expect(result.current.data?.runs[0].dispatch_id).toBe('new');
  });

  it('on a narrow panel the Settings view is narrow too, like the other views', async () => {
    const Real = globalThis.ResizeObserver;
    class Narrow {
      constructor(private cb: ResizeObserverCallback) {}
      observe() { this.cb([{ contentRect: { width: 600 } } as ResizeObserverEntry], this as unknown as ResizeObserver); }
      unobserve() {}
      disconnect() {}
    }
    globalThis.ResizeObserver = Narrow as unknown as typeof ResizeObserver;
    try {
      mockAccount.mockReturnValue(new Promise(() => {}));
      render(<QueryClientProvider client={new QueryClient()}><SwarmOutDashboard now={NOW} /></QueryClientProvider>);
      expect(screen.getByTestId('swarm-out-dashboard').dataset.compact).toBe('true');
      fireEvent.click(screen.getByRole('button', { name: i18n.t('swarmOut.view.settings') }));
      expect((await screen.findByTestId('swarm-out-settings')).dataset.compact).toBe('true');
    } finally {
      globalThis.ResizeObserver = Real;
    }
  });
});
