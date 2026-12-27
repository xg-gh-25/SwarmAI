/**
 * Tests for HistoryOverlay — the read-only History browser (方案 B).
 *
 * Covers:
 * - opens on `swarm:show-history`, renders the session list.
 * - debounced content search (searchService.searchSessions) + empty-query fallback.
 * - clicking a row PREVIEWS in-place (does NOT resume/close); loads messages read-only.
 * - "Resume in tab" calls onResume; overlay closes only when it returns true
 *   (all-busy → false → stays open).
 */
import { describe, it, expect, afterEach, beforeEach, vi } from 'vitest';
import { render, screen, cleanup, act, fireEvent, waitFor } from '@testing-library/react';

// jsdom lacks ResizeObserver; MessageBubble → UserMessageView uses it.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
(globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = ResizeObserverStub;

// react-i18next is not mocked: the app's i18n (test-setup) renders the real English text.

const searchSessions = vi.fn();
vi.mock('../../services/search', () => ({
  searchService: { searchSessions: (q: string) => searchSessions(q) },
}));

const getSessionMessagesPaginated = vi.fn();
const listSessions = vi.fn();
const shortTitles = vi.fn();
vi.mock('../../services/chat', () => ({
  chatService: {
    getSessionMessagesPage: async (id: string, turns: number) => ({ messages: await getSessionMessagesPaginated(id, turns), hasMore: false }),
    listSessions: (agentId?: string) => listSessions(agentId),
    shortTitles: (ids: string[]) => shortTitles(ids),
  },
}));
vi.mock('../../services/agents', () => ({
  agentsService: { list: () => Promise.resolve([{ id: 'a1', name: 'Swarm' }]) },
}));

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { HistoryContent } from './HistoryOverlay';
import type { ChatSession } from '../../types';

function mkSession(id: string, title: string): ChatSession {
  const now = new Date().toISOString();
  return { id, agentId: 'a1', title, createdAt: now, lastAccessedAt: now };
}

const SESSIONS = [mkSession('s1', 'Kubernetes chat'), mkSession('s2', 'Docker notes')];

// M3: HistoryOverlay → HistoryContent (OverlayHost registry). Content self-fetches
// sessions/agents from the query cache (mocked here) and takes handlers + agentId via
// props (was the ctx bridge). It renders immediately (host owns open) — no show-event.
function renderOverlay(overrides: { onResume?: () => boolean } = {}) {
  const onResume = vi.fn().mockReturnValue(overrides.onResume ? overrides.onResume() : true);
  const onDeleteSession = vi.fn();
  listSessions.mockResolvedValue(SESSIONS);
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <HistoryContent agentId="a1" onResume={onResume} onDeleteSession={onDeleteSession} close={() => {}} />
    </QueryClientProvider>,
  );
  return { onResume, onDeleteSession };
}

describe('HistoryOverlay (方案 B — read-only browser)', () => {
  // Real timers (was fake): HistoryContent self-fetches sessions via TanStack Query,
  // whose async resolution does not advance under fake timers. `findBy*` polls real
  // time for the async list; the search debounce (250ms) is waited on directly.
  beforeEach(() => {
    searchSessions.mockReset();
    getSessionMessagesPaginated.mockReset();
    getSessionMessagesPaginated.mockResolvedValue([]);
  });
  afterEach(() => {
    cleanup();
  });

  it('renders immediately (host-owned open), shows the self-fetched grouped list + empty preview', async () => {
    renderOverlay();
    // History content renders at once (host owns open); the session list is
    // self-fetched (mocked listSessions) → findBy polls until it lands.
    expect(screen.getByTestId('history-overlay')).toBeInTheDocument();
    expect(await screen.findByText('Kubernetes chat')).toBeInTheDocument();
    // preview pane starts empty
    expect(screen.getByText(/select a conversation to preview/i)).toBeInTheDocument();
  });

  it('a chat is listed by its short title, its first words under it; the ones seen without one are named once', async () => {
    const watched: Element[] = [];
    let see: (els: Element[]) => void = () => {};
    vi.stubGlobal('IntersectionObserver', class {
      constructor(cb: (e: { isIntersecting: boolean; target: Element }[]) => void) {
        see = (els) => cb(els.map((target) => ({ isIntersecting: true, target })));
      }
      observe(el: Element) { watched.push(el); }
      disconnect() {}
    });
    shortTitles.mockResolvedValue({ s2: 'Docker 笔记' });
    listSessions.mockResolvedValue([{ ...SESSIONS[0], shortTitle: 'K8s' }, SESSIONS[1], { ...mkSession('b1', '[Bot review] x'), unattended: true }]);
    render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <HistoryContent agentId="a1" onResume={vi.fn()} onDeleteSession={vi.fn()} close={vi.fn()} /></QueryClientProvider>);
    expect(await screen.findByText('K8s')).toBeInTheDocument();
    expect(screen.getByText('Kubernetes chat')).toBeInTheDocument();          // the first words, second line
    expect(screen.queryByText(/Swarm •/)).toBeNull();                         // one agent: its name says nothing
    expect([...new Set(watched)].map((e) => (e as HTMLElement).dataset.unnamed)).toEqual(['s2']);
    act(() => see(watched));
    expect(await screen.findByText('Docker 笔记')).toBeInTheDocument();
    act(() => see(watched));
    await act(async () => { await new Promise((r) => setTimeout(r, 400)); });
    expect(shortTitles).toHaveBeenCalledTimes(1);
    expect(shortTitles).toHaveBeenCalledWith(['s2']);
    vi.unstubAllGlobals();
    (globalThis as unknown as { ResizeObserver: unknown }).ResizeObserver = ResizeObserverStub;
  });

  it('what SwarmAI started by itself is apart, behind a switch that counts; a search splits the same way', async () => {
    const bot = { ...mkSession('b1', '[Bot review] of a change'), unattended: true };
    listSessions.mockResolvedValue([...SESSIONS, bot]);
    searchSessions.mockResolvedValue([SESSIONS[0], bot, { ...bot, id: 'b2', title: '[Bot review] again' }]);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <HistoryContent agentId="a1" onResume={vi.fn()} onDeleteSession={vi.fn()} close={vi.fn()} />
      </QueryClientProvider>);
    expect(await screen.findByText('Kubernetes chat')).toBeInTheDocument();
    expect(screen.queryByText(/Bot review/)).toBeNull();
    expect(screen.getByTestId('history-mine').textContent).toBe('Chats 2');
    fireEvent.click(screen.getByTestId('history-unattended'));
    expect(screen.getByText('[Bot review] of a change')).toBeInTheDocument();
    expect(screen.queryByText('Kubernetes chat')).toBeNull();
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'parser' } });
    expect(await screen.findByText('[Bot review] again')).toBeInTheDocument();
    expect(screen.getByTestId('history-unattended').textContent).toBe('Bots and automatic 2');
    expect(screen.queryByText('Kubernetes chat')).toBeNull();
    fireEvent.click(screen.getByTestId('history-mine'));
    expect(screen.getByText('Kubernetes chat')).toBeInTheDocument();
  });

  it('the switch stays while it is on, also once its last session is gone', async () => {
    listSessions.mockResolvedValue([...SESSIONS, { ...mkSession('b1', '[Bot review] x'), unattended: true }]);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><HistoryContent agentId="a1" onResume={vi.fn()} onDeleteSession={vi.fn()} close={vi.fn()} /></QueryClientProvider>);
    fireEvent.click(await screen.findByTestId('history-unattended'));
    listSessions.mockResolvedValue(SESSIONS);
    await act(async () => { await qc.invalidateQueries(); });
    await waitFor(() => expect(screen.queryByText('[Bot review] x')).toBeNull());
    fireEvent.click(screen.getByTestId('history-mine'));
    expect(screen.getByText('Kubernetes chat')).toBeInTheDocument();
  });

  it('a chat deleted while a search shows it leaves the results and the preview', async () => {
    listSessions.mockResolvedValue(SESSIONS);
    searchSessions.mockResolvedValue(SESSIONS);
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><HistoryContent agentId="a1" onResume={vi.fn()} onDeleteSession={vi.fn()} close={vi.fn()} /></QueryClientProvider>);
    await screen.findByText('Kubernetes chat');
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'chat' } });
    await screen.findByText(/2 results/i);
    fireEvent.click(screen.getByText('Kubernetes chat'));
    listSessions.mockResolvedValue(SESSIONS.slice(1));
    await act(async () => { await qc.invalidateQueries(); });
    await waitFor(() => expect(screen.queryByText('Kubernetes chat')).toBeNull());
    expect(screen.getByText(/1 result/i)).toBeInTheDocument();
    expect(searchSessions).toHaveBeenCalledTimes(1);
    listSessions.mockResolvedValue(SESSIONS);
  });

  it('clicking a row PREVIEWS in-place — does NOT resume or close', async () => {
    getSessionMessagesPaginated.mockResolvedValue([
      { id: 'm1', role: 'user', content: [{ type: 'text', text: 'hello world' }], createdAt: new Date().toISOString() },
    ]);
    const { onResume } = renderOverlay();
    const row = await screen.findByText('Kubernetes chat'); // self-fetched list
    fireEvent.click(row);
    // preview fetch uses the shared tab-load limit (200)
    expect(getSessionMessagesPaginated).toHaveBeenCalledWith('s1', 20);

    // resume NOT triggered by a row click; overlay still open + preview shown
    expect(onResume).not.toHaveBeenCalled();
    expect(screen.getByTestId('history-overlay')).toBeInTheDocument();
    expect(await screen.findByText('Read-only preview')).toBeInTheDocument();
  });

  it('Continue this chat calls onResume and closes when it lands (true)', async () => {
    const close = vi.fn();
    const onResume = vi.fn().mockReturnValue(true);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <HistoryContent agentId="a1" onResume={onResume} onDeleteSession={vi.fn()} close={close} />
      </QueryClientProvider>,
    );
    fireEvent.click(await screen.findByText('Kubernetes chat'));
    fireEvent.click(await screen.findByText(/continue this chat/i));
    expect(onResume).toHaveBeenCalledWith(expect.objectContaining({ id: 's1' }));
    // landed → the host's close() is called (host then unmounts the surface).
    expect(close).toHaveBeenCalledTimes(1);
  });

  it('does NOT close when onResume returns false (all tabs busy)', async () => {
    const close = vi.fn();
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <HistoryContent agentId="a1" onResume={() => false} onDeleteSession={vi.fn()} close={close} />
      </QueryClientProvider>,
    );
    fireEvent.click(await screen.findByText('Kubernetes chat'));
    fireEvent.click(await screen.findByText(/continue this chat/i));
    // busy → must NOT close; overlay stays open
    expect(close).not.toHaveBeenCalled();
    expect(screen.getByTestId('history-overlay')).toBeInTheDocument();
  });

  it('debounces then calls searchSessions and renders FTS results', async () => {
    searchSessions.mockResolvedValue([mkSession('s9', 'Untitled')]);
    renderOverlay();
    await screen.findByText('Kubernetes chat'); // list loaded

    const input = screen.getByPlaceholderText('Search conversations…');
    fireEvent.change(input, { target: { value: 'ingress' } });
    expect(searchSessions).not.toHaveBeenCalled();
    // real 250ms debounce → findBy polls for the result
    expect(await screen.findByText('Untitled')).toBeInTheDocument();
    expect(searchSessions).toHaveBeenCalledWith('ingress');
  });
});
