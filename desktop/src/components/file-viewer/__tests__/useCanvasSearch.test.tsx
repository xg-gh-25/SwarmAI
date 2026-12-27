/**
 * The Canvas search in its panel, with the real open-file handler (useCanvasHost) and only the
 * backend stood in for. Questions:
 * - does an earlier output open here as a file being looked at, and stay out of the outputs;
 * - is the Outputs page's list what is searched: newest first, by any of its names, never a
 *   file this chat already lists, notes only when asked for;
 * - does Escape close it and give the focus back; does another tab never see it open;
 * - is there none for a Hive's session.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { QueryClient, QueryClientProvider, onlineManager } from '@tanstack/react-query';
import type { Product } from '../../../services/radar';
import type { SessionArtifact } from '../../../services/canvasSession';

const api = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn(), post: vi.fn() }));
vi.mock('../../../services/api', () => ({ default: api, getApiBaseUrl: () => '' }));
vi.mock('../FileViewer', () => ({ default: () => <div /> }));

import FileViewerPanel from '../FileViewerPanel';
import { useCanvasHost } from '../../../hooks/useCanvasHost';
import { resetCanvasSession } from '../../../services/canvasSession';

const day = (n: number) => new Date(Date.now() - n * 86_400_000).toISOString();
const product = (path: string, days: number, extra: Partial<Product> = {}): Product => ({
  path, role: 'Deliverables', kind: 'content', gitignored: false, firstProduced: day(days), lastTouched: day(days), title: null, ...extra });
const MINE = 'Knowledge/Reports/weekly.md';
const NAV = 'Projects/AIDLC/deliverables/2026-12-20-nav/index.html';
const PRODUCTS = [
  product('Knowledge/Reports/old-plan.md', 9),
  product(NAV, 1, { title: 'Navigation study' }),
  product(MINE, 0),
  product('Knowledge/Notes/nav-notes.md', 3, { role: 'Knowledge' }),
];
const ROW: SessionArtifact = { path: MINE, absolutePath: `/ws/${MINE}`, role: 'Deliverables', product: true, starred: false,
  displayLabel: 'weekly.md', title: null, firstAt: day(0), lastAt: day(0), writes: 1, deleted: false, exists: true };
let products: () => Promise<{ data: Product[] }>;

function Host({ tab, session }: { tab: string; session: string | null }) {
  const c = useCanvasHost({ activeTabId: tab, sessionId: session, isStreaming: false });
  return (
    <>
      <textarea data-testid="chat-box" />
      <output data-testid="count">{c.referencedFiles.written.length}</output>
      <FileViewerPanel tabScopeKey={tab} initialFile={c.file ?? undefined} onClose={c.close} pinned={c.pinned} onTogglePin={c.togglePin}
        canvasTab={c.canvasTab} onCanvasTabChange={c.setCanvasTab} runsSessionId={session} referencedFiles={c.referencedFiles}
        collapse={c.collapse} setCollapse={c.setCollapse} isOpen onRevealCanvas={c.reveal} />
    </>
  );
}
const qc = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });
async function show(tab = 't1', session: string | null = 's1') {
  const client = qc();
  const ui = (t: string, s: string | null) => <QueryClientProvider client={client}><Host tab={t} session={s} /></QueryClientProvider>;
  const r = render(ui(tab, session));
  if (session) await waitFor(() => expect(screen.getAllByTestId('canvas-output-row')).toHaveLength(1));
  return { to: (t: string, s: string) => r.rerender(ui(t, s)) };
}
const openSearch = async () => {
  fireEvent.click(screen.getByTestId('canvas-search-button'));
  await screen.findByTestId('canvas-search-earlier');
};
const earlierNames = () => within(screen.getByTestId('canvas-search-earlier')).getAllByTestId('canvas-search-name').map((n) => n.textContent);
const asked = () => api.get.mock.calls.filter(([u]) => String(u).startsWith('/artifacts/products')).length;

beforeEach(() => {
  resetCanvasSession();
  products = async () => ({ data: PRODUCTS });
  api.get.mockReset().mockImplementation(async (url: string, opts?: { params?: { path?: string } }) => {
    if (url.startsWith('/canvas/session/')) return { data: { artifacts: [ROW], changes: { cards: [], landings: [] } } };
    if (url.startsWith('/artifacts/products')) return products();
    if (url === '/workspace/file/resolve') return { data: { resolved_path: opts?.params?.path } };
    if (url.startsWith('/swarm-out/runs')) return { data: { runs: [], asks: [], answered: [], errors: [] } };
    return { data: {} };
  });
});
afterEach(() => cleanup());

describe('the Canvas search', () => {
  it('opens an earlier output as a file being looked at, not as one of this chat\'s', async () => {
    await show();
    await openSearch();
    expect(earlierNames()).toEqual(['Navigation study', 'Old plan']);        // newest first; no note, not this chat's own
    fireEvent.change(screen.getByTestId('canvas-search-field'), { target: { value: 'navigation' } });
    await waitFor(() => expect(earlierNames()).toEqual(['Navigation study']));
    await waitFor(() => expect(screen.getByRole('option', { selected: true })).toHaveAttribute('data-path', NAV));
    expect(within(screen.getByTestId('canvas-search-earlier')).getByTestId('canvas-search-where')).toHaveTextContent('AIDLC');
    expect(screen.getByTestId('canvas-search-earlier')).toHaveTextContent('Yesterday');
    fireEvent.keyDown(screen.getByTestId('canvas-search-field'), { key: 'Enter' });
    const row = await screen.findByTestId('canvas-browsing-row');
    expect(row).toHaveTextContent('Navigation study');
    expect(row).toHaveAttribute('title', `Navigation study\n${NAV}`);
    expect(screen.getAllByTestId('canvas-output-row')).toHaveLength(1);
    expect(screen.getByTestId('count')).toHaveTextContent('1');
    expect(screen.queryByTestId('canvas-search')).toBeNull();
    expect(screen.getByTestId('canvas-search-button')).toHaveFocus();
  });

  it('typed, it reaches the notes too, from one read of the list', async () => {
    await show();
    await openSearch();
    fireEvent.change(screen.getByTestId('canvas-search-field'), { target: { value: 'nav' } });
    await waitFor(() => expect(earlierNames()).toEqual(['Navigation study', 'Nav notes']));
    expect(asked()).toBe(1);
  });

  it('two of one name: the Brain tells them apart, the folder only within one Brain', async () => {
    const page = (path: string, n: number) => product(path, n, { title: 'Study' });
    products = async () => ({ data: [page('Projects/A/deliverables/v1/index.html', 1), page('Projects/B/deliverables/v1/index.html', 2), page('Projects/B/deliverables/v2/index.html', 3)] });
    await show();
    await openSearch();
    expect(screen.getAllByTestId('canvas-search-where').map((w) => w.textContent)).toEqual(['A', 'B · v1', 'B · v2']);
  });

  it('stands in the list\'s place, and the list comes back', async () => {
    await show();
    await openSearch();
    expect(screen.getByTestId('canvas-outputs-list').className).toBe('hidden');
    fireEvent.click(screen.getByTestId('canvas-search-button'));
    expect(screen.queryByTestId('canvas-search')).toBeNull();
    expect(screen.getByTestId('canvas-outputs-list').className).not.toBe('hidden');
  });

  it('Escape closes it and gives the focus back; from the chat box it leaves the focus there', async () => {
    await show();
    await openSearch();
    fireEvent.keyDown(screen.getByTestId('canvas-search-field'), { key: 'Escape' });
    expect(screen.queryByTestId('canvas-search')).toBeNull();
    expect(screen.getByTestId('canvas-search-button')).toHaveFocus();
    await openSearch();
    screen.getByTestId('chat-box').focus();
    fireEvent.keyDown(screen.getByTestId('chat-box'), { key: 'Escape' });
    expect(screen.queryByTestId('canvas-search')).toBeNull();
    expect(screen.getByTestId('chat-box')).toHaveFocus();
  });

  it('a failed read says so; a list already held is used instead', async () => {
    products = async () => { throw new Error('down'); };
    await show();
    fireEvent.click(screen.getByTestId('canvas-search-button'));
    await screen.findByTestId('canvas-search-failed');
    products = async () => ({ data: PRODUCTS });
    fireEvent.click(screen.getByTestId('canvas-search-retry'));
    await screen.findByTestId('canvas-search-earlier');
    // half an hour later the list is asked for again, and cannot be read
    const later = vi.spyOn(Date, 'now').mockReturnValue(Date.now() + 1_800_000);
    products = async () => { throw new Error('down'); };
    const before = asked();
    fireEvent.change(screen.getByTestId('canvas-search-field'), { target: { value: 'plan' } });
    await waitFor(() => expect(earlierNames()).toEqual(['Old plan']));
    expect(asked()).toBe(before + 1);
    later.mockRestore();
  });

  it('is closed on another chat tab, and when coming back', async () => {
    const { to } = await show();
    await openSearch();
    await act(async () => { to('t2', 's2'); });
    expect(screen.queryByTestId('canvas-search')).toBeNull();
    await act(async () => { to('t1', 's1'); });
    expect(screen.queryByTestId('canvas-search')).toBeNull();
  });

  it('stays open when a new chat gets its session, whose files leave the earlier ones', async () => {
    const { to } = await show('t1', null);
    await openSearch();
    fireEvent.change(screen.getByTestId('canvas-search-field'), { target: { value: 'weekly' } });
    await waitFor(() => expect(earlierNames()).toEqual(['Weekly']));
    await act(async () => { to('t1', 's1'); });
    expect(await screen.findByTestId('canvas-search-own')).toHaveTextContent('Weekly');
    expect(screen.getByTestId('canvas-search-field')).toHaveValue('weekly');
    expect(screen.queryByTestId('canvas-search-earlier')).toBeNull();
  });

  it('what this chat made is among the earlier ones once the tab has a new session', async () => {
    const { to } = await show();
    await openSearch();
    expect(earlierNames()).not.toContain('Weekly');
    await act(async () => { to('t1', null); });
    await waitFor(() => expect(earlierNames()).toEqual(['Weekly', 'Navigation study', 'Old plan']));
    expect(screen.queryByTestId('canvas-search-own')).toBeNull();
  });

  it('reads the list when the browser reports no network (the backend is on this machine)', async () => {
    onlineManager.setOnline(false);
    try {
      await show();
      await openSearch();
      expect(earlierNames()).toContain('Old plan');
    } finally { onlineManager.setOnline(true); }
  });

  it('an empty list held from the first read is not passed off as "none" when the next read fails', async () => {
    products = async () => ({ data: [] });
    await show();
    fireEvent.click(screen.getByTestId('canvas-search-button'));
    await waitFor(() => expect(screen.getByTestId('canvas-search-status')).toHaveTextContent('No earlier outputs.'));
    products = async () => { throw new Error('down'); };
    fireEvent.change(screen.getByTestId('canvas-search-field'), { target: { value: 'plan' } });
    expect(await screen.findByTestId('canvas-search-failed')).toBeInTheDocument();
  });

  it('the list\'s arrow ends the search and does what it says', async () => {
    await show();
    await openSearch();
    expect(screen.getByTestId('canvas-outputs-caret')).toHaveAccessibleName(/hide/i);
    fireEvent.click(screen.getByTestId('canvas-outputs-caret'));
    expect(screen.queryByTestId('canvas-search')).toBeNull();
    expect(screen.getByTestId('canvas-outputs-list').className).toBe('hidden');
  });

  it('is closed by going to another Canvas tab', async () => {
    await show();
    await openSearch();
    fireEvent.click(screen.getByTestId('canvas-tab-changes'));
    expect(screen.queryByTestId('canvas-search')).toBeNull();
  });

  it('a Hive\'s session has none', async () => {
    const client = qc();
    render(<QueryClientProvider client={client}><Host tab="hive-session:so_1" session="s1" /></QueryClientProvider>);
    expect(await screen.findByTestId('canvas-content-controls')).toBeInTheDocument();
    expect(screen.queryByTestId('canvas-search-button')).toBeNull();
  });
});
