/**
 * OverlayHost E2E — the show-event → open ACT contract, driven through the REAL
 * registry (run_fdeaead8, M4/M5). This is the regression guard for the exact bug the
 * M4 migration nearly shipped: after surfaces moved off the legacy useExclusiveOverlay
 * bus, a `swarm:show-<id>` event (the agent's ui_action ACT vocabulary + a nav card)
 * must OPEN the mapped surface — not close-only, not no-op.
 *
 * Unlike OverlayHost.test (which registers a throwaway surface to test geometry), this
 * mounts the ACTUAL `overlaySurfaces` registrations + OverlayProvider + OverlayHost and
 * fires the real window events, so a future migration that re-breaks the event→open
 * wiring (or renames an id off its event suffix) goes RED here.
 *
 * The surfaces self-fetch data; we mock the services to the empty/loading shape (this
 * test asserts the surface MOUNTS on its event, not its data rendering — that is each
 * surface's own suite). ChatPage-owned ctx bridge handlers are absent (undefined) —
 * exactly the pre-bridge state a render fn must null-guard.
 */
import { describe, it, expect, afterEach, vi, beforeEach } from 'vitest';
import { render, screen, act, cleanup, fireEvent, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { OverlayProvider } from '../../contexts/OverlayContext';
import { LayoutProvider } from '../../contexts/LayoutContext';
import { ExplorerProvider } from '../../contexts/ExplorerContext';
import { OverlayHost } from './OverlayHost';
import './overlaySurfaces'; // side-effect: register the REAL surfaces
import { OVERLAY_CHUNK } from './overlayChunks';

// jsdom lacks ResizeObserver (used by explorer/message children of some surfaces).
class ResizeObserverStub { observe() {} unobserve() {} disconnect() {} }
(globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = ResizeObserverStub;

// react-i18next is not mocked: the surfaces render with the app's i18n (test-setup),
// so Trans and every other react-i18next export they use are the real ones.

// Stub every service a registered surface self-fetches, to a benign empty shape.
vi.mock('../../services/todos', () => ({
  todosService: {
    list: vi.fn().mockResolvedValue([]),
    history: vi.fn().mockResolvedValue({ todos: [], count: 0 }),
  },
}));
vi.mock('../../services/jobs', () => ({
  jobsService: {
    fetchRoster: vi.fn().mockResolvedValue([]),
  },
}));
vi.mock('../../services/pipelines', () => ({
  pipelinesService: {
    fetchAnalytics: vi.fn().mockResolvedValue({ overall: null, trend: [], byProject: [] }),
    fetchActivePipelines: vi.fn().mockResolvedValue([]),
  },
}));
vi.mock('../../services/pollinate', () => ({
  pollinateService: {
    fetchWorks: vi.fn().mockResolvedValue({ works: [], skipped: 0 }),
    fetchEval: vi.fn().mockResolvedValue(null),
  },
  assetThumbUrl: (p: string) => p,
}));
// C&M / Library / Eval hit api.get; make it reject-safe (surface shows an error/empty,
// still MOUNTS — which is all this contract test asserts).
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  return { ...actual, default: { get: vi.fn(async (url: string) => ({
    data: url.startsWith('/swarm-out/runs') ? { runs: [], asks: [], errors: [] } : {} })) } };
});
vi.mock('../../services/chat', () => ({
  chatService: {
    listSessions: vi.fn().mockResolvedValue([]),
    getSessionMessagesPaginated: vi.fn().mockResolvedValue([]),
    getSessionMessagesPage: vi.fn().mockResolvedValue({ messages: [], hasMore: false }),
  },
}));
vi.mock('../../services/agents', () => ({
  agentsService: {
    list: vi.fn().mockResolvedValue([]),
    getDefault: vi.fn().mockResolvedValue({ id: 'a1', name: 'Swarm' }),
  },
}));
// SwarmWS surface renders WorkspaceExplorer, which needs ExplorerProvider (in prod the
// host is nested inside it — overlaySurfaces.tsx documents this). Mock the tree service.
vi.mock('../../services/workspace', () => ({
  workspaceService: {
    getTree: vi.fn().mockResolvedValue([]),      // ExplorerContext expects a node ARRAY
    refreshTree: vi.fn().mockResolvedValue([]),
  },
}));

function renderHost() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ExplorerProvider>
        <LayoutProvider><OverlayProvider><OverlayHost /></OverlayProvider></LayoutProvider>
      </ExplorerProvider>
    </QueryClientProvider>,
  );
}

beforeEach(async () => {
  vi.clearAllMocks();
  // Every surface is React.lazy (overlayChunks) — pre-resolve their
  // dynamic import()s so this test exercises the event→open WIRING (its job), not the
  // chunk-fetch timing. Without this the Suspense fallback ("Loading…") is what
  // findByTestId sees for the lazy surfaces. The eager surfaces are unaffected.
  // Every overlay's content is lazy (overlayChunks): load them all first.
  await Promise.all(Object.values(OVERLAY_CHUNK).map((load) => load()));
});
afterEach(cleanup);

// Each agent-openable surface: its swarm:show-<id> event → the content testid the
// registered render fn produces. This is the ACT contract, id-by-id.
const SURFACES: Array<{ event: string; testid: string; label: string; view?: string }> = [
  { event: 'swarm:show-needs-you', testid: 'needs-page', label: 'Needs You' },
  { event: 'swarm:show-todo', testid: 'needs-page', label: 'Needs You, at the person’s own list' },
  { event: 'swarm:show-jobs', testid: 'bots-overlay', label: 'Bots, on its jobs' },
  { event: 'swarm:show-brain-hub', testid: 'brain-page', label: 'Brain' },
  { event: 'swarm:show-pollinate', testid: 'outputs-page', label: 'Outputs, decks and videos', view: 'pollinate' },
  { event: 'swarm:show-swarmws', testid: 'outputs-folders', label: 'Outputs, by folder', view: 'swarmws' },
  { event: 'swarm:show-new-brain', testid: 'new-brain-overlay', label: 'New Brain' },
  { event: 'swarm:show-artifacts', testid: 'outputs-page', label: 'Outputs', view: 'artifacts' },
];

it('the views of Outputs are one page: going from one to another keeps what was typed', async () => {
  renderHost();
  const go = async (id: string) => { await act(async () => { window.dispatchEvent(new CustomEvent(`swarm:show-${id}`)); await Promise.resolve(); }); };
  await go('artifacts');
  fireEvent.change(await screen.findByTestId('outputs-search'), { target: { value: 'deck' } });
  await go('pollinate');
  expect(screen.getByTestId('outputs-view').dataset.view).toBe('pollinate');
  expect((screen.getByTestId('outputs-search') as HTMLInputElement).value).toBe('deck');
  fireEvent.click(screen.getByTestId('outputs-kind-folders'));
  expect(screen.getByTestId('page-stage').dataset.page).toBe('swarmws');
});

describe('OverlayHost E2E — swarm:show-<id> OPENS the mapped real surface (agent ACT contract)', () => {
  for (const s of SURFACES) {
    it(`${s.event} → opens ${s.label}`, async () => {
      renderHost();
      // nothing open initially
      expect(screen.queryByTestId('page-stage')).toBeNull();
      // fire the exact event the agent ui_action / nav card dispatches
      await act(async () => {
        window.dispatchEvent(new CustomEvent(s.event));
        await Promise.resolve();
      });
      // the host mounted the mapped surface (its page + this surface's content)
      expect(screen.getByTestId('page-stage')).toBeInTheDocument();
      expect(await screen.findByTestId(s.testid)).toBeInTheDocument();
      if (s.view) expect(screen.getByTestId('outputs-view').dataset.view).toBe(s.view);
    });
  }

  it('a second show-event REPLACES the first (single-slot mutual exclusion)', async () => {
    renderHost();
    await act(async () => { window.dispatchEvent(new CustomEvent('swarm:show-todo')); await Promise.resolve(); });
    expect(await screen.findByTestId('needs-page')).toBeInTheDocument();
    await act(async () => { window.dispatchEvent(new CustomEvent('swarm:show-jobs')); await Promise.resolve(); });
    // Needs You gone, Jobs shown — exactly one surface open
    expect(screen.queryByTestId('needs-page')).toBeNull();
    expect(await screen.findByTestId('bots-overlay')).toBeInTheDocument();
  });

  it('needs-you and todo are one page: a line being typed is still there', async () => {
    renderHost();
    await act(async () => { window.dispatchEvent(new CustomEvent('swarm:show-needs-you')); await Promise.resolve(); });
    const line = await screen.findByTestId('todo-line');
    fireEvent.change(line, { target: { value: 'half a line' } });
    await act(async () => { window.dispatchEvent(new CustomEvent('swarm:show-todo')); await Promise.resolve(); });
    expect(screen.getByTestId('page-stage').dataset.page).toBe('todo');
    expect(screen.getByTestId('todo-line')).toBe(line);
    expect(line).toHaveValue('half a line');
    expect(document.activeElement).toBe(line);
  });

  it('back-to-chat closes the open surface', async () => {
    renderHost();
    await act(async () => { window.dispatchEvent(new CustomEvent('swarm:show-context')); await Promise.resolve(); });
    expect(screen.getByTestId('page-stage')).toBeInTheDocument();
    await act(async () => {
      window.dispatchEvent(new CustomEvent('swarm:back-to-chat'));
      await Promise.resolve();
    });
    await waitFor(() => expect(screen.queryByTestId('page-stage')).toBeNull());
  });
});
