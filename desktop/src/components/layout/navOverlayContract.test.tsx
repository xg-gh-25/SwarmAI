/**
 * Every surface of the app against its place (navTable), in the real nav and host.
 *
 * Renders the REAL LeftNav next to the REAL OverlayHost with the registered surfaces,
 * through the real providers. Only the HTTP boundary (services/api) and the pty are mocked:
 * every surface's own service code runs, so a fetch counted here is a real request the app
 * would make. For each surface it checks:
 *
 *   opens       the page of this surface is shown
 *   title       the page is named by its place, in the nav's own words
 *   selected    exactly the nav entry of that place is pressed
 *   tab         the surface's own tab (or the Settings list entry) is the current one
 *   prefetch    hovering the nav entry reads what its first surface needs
 *   refetch     opening it again inside the cache window sends no new request
 *
 * Every failure is a signature `<id>:<check>`; the set must be empty.
 */
import { describe, it, expect, vi, afterEach, beforeAll } from 'vitest';
import { render, cleanup, act, fireEvent, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { useEffect, type ReactNode } from 'react';
import { LayoutProvider, useLayout } from '../../contexts/LayoutContext';
import { OverlayProvider, useOverlay } from '../../contexts/OverlayContext';
import { TerminalProvider } from '../../contexts/TerminalContext';
import { ToastProvider } from '../../contexts/ToastContext';
import { ExplorerProvider } from '../../contexts/ExplorerContext';
import { ThemeProvider } from '../../contexts/ThemeContext';
import { HealthProvider } from '../../contexts/HealthContext';
import { LeftNav } from './LeftNav';
import { PLACES, SURFACES, type PlaceId } from './navTable';
import { OVERLAY_IDS, type OverlayId } from './overlayIds';
import { OverlayHost } from './OverlayHost';
import './overlaySurfaces';
import { OVERLAY_CHUNK } from './overlayChunks';

class ResizeObserverStub { observe() {} unobserve() {} disconnect() {} }
(globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = ResizeObserverStub;

vi.mock('react-i18next', () => ({ useTranslation: () => ({ t: (k: string) => k, i18n: { language: 'en' } }), initReactI18next: { type: '3rdParty', init: () => {} } }));
vi.mock('../../services/tauri', async () => {
  const actual = await vi.importActual<typeof import('../../services/tauri')>('../../services/tauri');
  return { ...actual, isDesktop: () => true };
});
vi.mock('../../services/pty', () => ({
  spawn: vi.fn(() => ({
    pid: 1, onData: vi.fn(() => ({ dispose: vi.fn() })), onExit: vi.fn(() => ({ dispose: vi.fn() })),
    write: vi.fn(), resize: vi.fn(), kill: vi.fn(),
  })),
}));

// The HTTP boundary: every GET is recorded and answered with an empty shape.
const calls: string[] = [];
const OBJECT_URLS = ['/ddd/brains', '/jobs/status', '/eval/health', '/eval/golden-set', '/eval/governance',
  '/eval/context-health', '/eval/brain', '/library/native', '/library/recent',
  '/library/mounts', '/attention', '/settings',
  '/pollinate/works', '/pollinate/eval', '/pipelines/analytics', '/todos/history',
  '/inbox/counts', '/inbox/sends', '/inbox/trends'];
function answer(url: string): unknown {
  if (url === '/swarm-out/runs') return { runs: [], asks: [], errors: [] };
  if (url.startsWith('/ddd/brains')) return { brains: [], pinned: [] };
  return OBJECT_URLS.some((p) => url.startsWith(p)) ? {} : [];
}
vi.mock('../../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/api')>();
  const get = vi.fn(async (url: string) => { calls.push(url); return { data: answer(url), headers: {}, status: 200 }; });
  const other = vi.fn(async () => ({ data: {}, headers: {}, status: 200 }));
  return { ...actual, default: { get, post: other, put: other, patch: other, delete: other,
    interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } }, defaults: { headers: {} } } };
});

// services/chat reaches services/api through an import cycle, so it holds the REAL
// axios instance, not the mock above: record its session list here instead.
vi.mock('../../services/chat', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/chat')>();
  return { ...actual, chatService: { ...actual.chatService,
    listSessions: vi.fn(async () => { calls.push('/chat/sessions'); return []; }) } };
});

// What the first surface of a place reads (Settings' own reads are not cached queries).
const FETCHES: Partial<Record<PlaceId, string[]>> = {
  chats: ['/chat/sessions'], outputs: ['/artifacts'], bots: ['/bots', '/inbox'], brain: ['/ddd/brains'],
};
/** Not pages here: `pipeline` is a view of Swarm Out, `jobs` a page inside Bots. */
const ROUTED = new Set<OverlayId>(['pipeline', 'jobs']);

// ── Harness ────────────────────────────────────────────────────────────────────
let probe: { layout: ReturnType<typeof useLayout>; overlay: ReturnType<typeof useOverlay> } | null = null;
function Probe() {
  const layout = useLayout();
  const overlay = useOverlay();
  useEffect(() => { probe = { layout, overlay }; });
  return null;
}

function renderApp() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const wrap = (c: ReactNode) => (
    <ThemeProvider><QueryClientProvider client={qc}><ToastProvider><HealthProvider><LayoutProvider><ExplorerProvider>
      <OverlayProvider><TerminalProvider>{c}</TerminalProvider></OverlayProvider>
    </ExplorerProvider></LayoutProvider></HealthProvider></ToastProvider></QueryClientProvider></ThemeProvider>
  );
  return render(wrap(<><LeftNav /><div style={{ position: 'relative' }}><OverlayHost /></div><Probe /></>));
}

const settle = async (ms = 0) => {
  await act(async () => {
    for (let i = 0; i < 5; i++) await Promise.resolve();
    await new Promise((r) => setTimeout(r, ms));
    for (let i = 0; i < 5; i++) await Promise.resolve();
  });
};
const isOpen = () => screen.queryByTestId('page-stage') != null;
const count = (prefixes: string[]) => calls.filter((u) => prefixes.some((p) => u.startsWith(p))).length;

function checkSurface(id: OverlayId, fail: (check: string) => void) {
  const { place, parent } = SURFACES[id];
  const stage = screen.queryByTestId('page-stage');
  if (stage?.dataset.page !== id) { fail('opens'); return; }
  if (stage.getAttribute('aria-label') !== PLACES[place].labelKey) fail('title');
  const pressed = [...screen.getByTestId('left-sidebar').querySelectorAll<HTMLElement>('[aria-pressed="true"]')].map((e) => e.dataset.navId);
  // Needs You's row is ChatPage's, not rendered here
  if (JSON.stringify(pressed) !== JSON.stringify(place === 'needs-you' ? [] : [place])) fail('selected');
  if (!parent && PLACES[place].tabs && screen.queryByTestId(`page-tab-${id}`)?.getAttribute('aria-selected') !== 'true') fail('tab');
}

async function checkPlace(place: PlaceId, fetches: string[], fail: (check: string) => void) {
  const key = screen.getByTestId(`nav-${place}`);
  const before = count(fetches);
  fireEvent.mouseEnter(key);
  await settle();
  if (count(fetches) === before) fail('prefetch');
  fireEvent.click(key);
  await settle(20);
  if (!isOpen()) { fail('opens'); return; }
  fireEvent.click(key);
  await settle();
  const read = count(fetches);
  fireEvent.click(key);
  await settle(20);
  if (count(fetches) > read) fail('refetch');
}

beforeAll(async () => {
  await Promise.all(Object.values(OVERLAY_CHUNK).map((load) => load()));   // every content is lazy
});
afterEach(() => { cleanup(); probe = null; });

describe('surfaces and their places', () => {
  it('every surface opens as a page of its place', async () => {
    const found: string[] = [];
    renderApp();
    await settle();
    act(() => { probe!.overlay.setAgentId('agent-1'); });   // ChatPage publishes it
    for (const id of OVERLAY_IDS) {
      if (ROUTED.has(id)) continue;
      act(() => { probe!.overlay.openOverlay(id); });
      await settle(20);
      checkSurface(id, (c) => found.push(`${id}:${c}`));
    }
    expect(found).toEqual([]);
  }, 60_000);

  it('each place reads its data on hover and not again on a second open', async () => {
    const found: string[] = [];
    for (const [place, fetches] of Object.entries(FETCHES) as [PlaceId, string[]][]) {
      calls.length = 0;
      renderApp();
      await settle();
      act(() => { probe!.overlay.setAgentId('agent-1'); });
      await settle();
      await checkPlace(place, fetches, (c) => found.push(`${place}:${c}`));
      cleanup();
    }
    expect(found).toEqual([]);
  }, 60_000);
});
