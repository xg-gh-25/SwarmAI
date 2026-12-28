/**
 * WorkspaceOverlay (design workspace-working-location.md v5, T7–T9).
 *
 * Methodology: the real overlay, real ExplorerProvider and real services over a
 * mocked `services/api` that records every GET; the SwarmWS tree view itself
 * (VirtualizedTree) is stubbed. Plus static checks on the app shell.
 *
 * Invariants:
 * - T7 nothing is fetched at app start or polled: no ExplorerProvider in the shell,
 *   no setInterval in ExplorerContext; opening fetches ONLY the shown location
 *   (SwarmWS at depth 2); a repo is fetched when its tab is first shown (depth 1);
 *   refresh rescans (fresh=true) that location only.
 * - T8 each location is standalone: tabs carry no stats; a repo's open folders,
 *   filter and show-hidden survive switching away and back; dot entries are hidden
 *   until shown; a repo row has no write action.
 * - T9 a repo that fails to load shows its own error + Retry; SwarmWS still works.
 */
import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor, within, act } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';

const calls: { url: string; params: Record<string, unknown>; timeout?: number }[] = [];
let failRepoTree = false;
/** what the backend calls the checkout: its own path, or the project linked to it */
let linked = '/Users/me/swarmai/';
/** how the question what a file is called is answered, when a test says so */
let resolve: ((path: string) => Promise<{ data: { resolved_path: string } }>) | null = null;
/** Reads that never answer (a backend stuck in its nav pool): they end only by the
 *  request's own timeout, as axios ends them. Without a timeout they never end. */
const hang = new Set<string>();
const hung = (timeout?: number) => new Promise<never>((_, reject) => {
  if (timeout) setTimeout(() => reject(new Error(`timeout of ${timeout}ms exceeded`)), timeout);
});

const REPO = { key: 'r_abc', label: 'swarmai', kind: 'repo', path: '/Users/me/swarmai' };
const LOCS = [{ key: 'swarmws', label: 'SwarmWS', kind: 'default', path: '/Users/me/.swarm-ai/SwarmWS' }, REPO];
const REPO_TOP = [
  { name: '.kiro', path: '.kiro', type: 'directory', children: null, hidden: true, changed_count: 2 },
  { name: 'backend', path: 'backend', type: 'directory', children: null, changed_count: 1 },
  { name: 'AGENTS.md', path: 'AGENTS.md', type: 'file', children: null, git_status: 'modified' },
];
const BACKEND_KIDS = [{ name: 'main.py', path: 'backend/main.py', type: 'file', children: null }];

vi.mock('../../services/api', () => ({
  default: {
    get: vi.fn(async (url: string, cfg?: { params?: Record<string, unknown>; timeout?: number }) => {
      const [path, qs] = url.split('?');
      const params = { ...Object.fromEntries(new URLSearchParams(qs ?? '')), ...(cfg?.params ?? {}) };
      calls.push({ url: path, params, timeout: cfg?.timeout });
      if (hang.has(path)) return hung(cfg?.timeout);
      if (path === '/workspace/locations') return { data: LOCS, headers: {} };
      if (path === '/workspace/summary') {
        return { data: params.location === 'swarmws' ? { changed: 3 } : { changed: 2, last_commit_at: 1 }, headers: {} };
      }
      if (path === '/workspace/tree' && params.location === REPO.key) {
        if (failRepoTree) throw new Error('boom');
        return { data: REPO_TOP, headers: {} };
      }
      if (path === '/workspace/tree') {
        return { data: [{ name: 'Knowledge', path: 'Knowledge', type: 'directory', children: [
          { name: 'Notes', path: 'Knowledge/Notes', type: 'directory', children: null }] },
          { name: '.artifacts', path: '.artifacts', type: 'directory', children: null }], headers: {} };
      }
      if (path === '/workspace/file/resolve' && resolve) return resolve(String(params.path));
      if (path === '/workspace/file/resolve') return { data: { resolved_path: String(params.path).replace('/Users/me/swarmai/', linked) } };
      if (path === '/workspace/tree/expand') return { data: params.path === '.kiro' ? [] : BACKEND_KIDS, headers: {} };
      return { data: {}, headers: {} };
    }),
    post: vi.fn(), put: vi.fn(), delete: vi.fn(),
  },
  isApiError: () => false,
}));
let moved: (from: string, to: string | null) => void = () => {};
let held: (path: string) => string | null = () => null;
vi.mock('./VirtualizedTree', () => ({
  default: function Tree({ onOpenFile, onShowFile, onMoved, heldBy, onFiles, openPath }: {
    onOpenFile: (p: string) => void; onShowFile: (p: string) => void; onMoved: (from: string, to: string | null) => void; heldBy: (path: string) => string | null; onFiles: (p: string[]) => void; openPath: string | null;
  }) {
    React.useEffect(() => { onFiles(['Knowledge/a.md', 'Knowledge/b.md']); }, [onFiles]);
    moved = onMoved; held = heldBy;
    return <><button data-testid="virtualized-tree" data-open={openPath ?? ''} onClick={() => onOpenFile('Knowledge/a.md')} />
      <button data-testid="tree-menu-open" onClick={() => onShowFile('Knowledge/a.md')} /></>;
  },
}));
vi.mock('../file-viewer/FileViewer', () => ({ default: (p: { initialFile: { filePath: string } }) => <div data-testid="viewer">{p.initialFile.filePath}</div> }));

import WorkspaceOverlay from './WorkspaceOverlay';
import { flattenRows } from './RepoPane';
import { PageCanvasFrame, PageFileViewers } from '../places/PageCanvas';
import { pageFiles } from '../places/pageFiles';
import { setLastWorkspaceLocation } from '../layout/overlayQueries';
import { WORKSPACE_READ_TIMEOUT_MS } from '../../services/workspace';

const SRC = join(__dirname, '..', '..');
const of = (url: string) => calls.filter((c) => c.url === url);

function mount() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(<QueryClientProvider client={qc}><PageFileViewers shown="outputs" /><PageCanvasFrame place="outputs"><WorkspaceOverlay leave={() => {}} /></PageCanvasFrame></QueryClientProvider>);
}

beforeEach(() => { calls.length = 0; failRepoTree = false; linked = '/Users/me/swarmai/'; resolve = null; hang.clear(); setLastWorkspaceLocation('swarmws'); sessionStorage.clear(); });
afterEach(() => { cleanup(); act(() => pageFiles.reset()); vi.useRealTimers(); });

describe('one page for all locations', () => {
  it('each location keeps its own place in the scroll of the page', async () => {
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(<QueryClientProvider client={qc}><PageCanvasFrame place="outputs"><div className="pl-work" data-testid="page"><WorkspaceOverlay leave={() => {}} /></div></PageCanvasFrame></QueryClientProvider>);
    const page = screen.getByTestId('page');
    const repo = await screen.findByTestId(`workspace-tab-${REPO.key}`);
    page.scrollTop = 900;
    fireEvent.click(repo);
    expect(page.scrollTop).toBe(0);
    page.scrollTop = 40;
    fireEvent.click(screen.getByTestId('workspace-tab-swarmws'));
    expect(page.scrollTop).toBe(900);
    fireEvent.click(repo);
    expect(page.scrollTop).toBe(40);
  });

  it('Cmd+O asks for a file at a repository too, where its button does not stand, and once', async () => {
    const asked = vi.spyOn(HTMLInputElement.prototype, 'click').mockImplementation(() => {});
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    mount();
    fireEvent.click(await screen.findByTestId(`workspace-tab-${REPO.key}`));
    expect(screen.queryByTestId('open-file-button')).toBeNull();
    document.dispatchEvent(new CustomEvent('swarm:open-file-dialog'));
    await waitFor(() => expect(asked).toHaveBeenCalled());
    fireEvent.click(screen.getByTestId('workspace-tab-swarmws'));
    document.dispatchEvent(new CustomEvent('swarm:open-file-dialog'));
    await waitFor(() => expect(asked).toHaveBeenCalledTimes(2));
    vi.restoreAllMocks();
  });
});

describe('T7 — fetch only what is shown, never poll', () => {
  it('the app shell mounts no ExplorerProvider and ExplorerContext has no timer', () => {
    expect(readFileSync(join(SRC, 'components/layout/ThreeColumnLayout.tsx'), 'utf8')).not.toMatch(/<ExplorerProvider/);
    expect(readFileSync(join(SRC, 'contexts/ExplorerContext.tsx'), 'utf8')).not.toMatch(/setInterval\(/);
  });

  it('opening fetches SwarmWS only; a repo is fetched when its tab is shown', async () => {
    mount();
    await waitFor(() => expect(of('/workspace/tree').length).toBe(1));
    expect(of('/workspace/tree')[0].params).toMatchObject({ depth: '2' });
    await waitFor(() => expect(of('/workspace/summary').map((c) => c.params.location)).toEqual(['swarmws']));
    expect(calls.some((c) => c.params.location === REPO.key)).toBe(false);

    fireEvent.click(await screen.findByTestId(`workspace-tab-${REPO.key}`));
    await screen.findByTestId('repo-row-backend');
    const repoTree = of('/workspace/tree').filter((c) => c.params.location === REPO.key);
    expect(repoTree).toHaveLength(1);
    expect(repoTree[0].params).toMatchObject({ depth: 1 });
    expect(of('/workspace/tree').filter((c) => c.params.location !== REPO.key)).toHaveLength(1);
  });

  it('refresh rescans the shown location only', async () => {
    setLastWorkspaceLocation(REPO.key);
    mount();
    await screen.findByTestId('repo-row-backend');
    const before = calls.length;
    fireEvent.click(screen.getByTestId('workspace-refresh'));
    await waitFor(() => expect(of('/workspace/tree').some((c) => c.params.fresh === true)).toBe(true));
    const after = calls.slice(before);
    expect(after.every((c) => c.params.location === REPO.key)).toBe(true);
    // reopening on a remembered repo never fetched SwarmWS
    expect(calls.some((c) => c.url !== '/workspace/locations' && c.params.location !== REPO.key)).toBe(false);
  });
});

describe('SwarmWS pane (depth-2 first fetch)', () => {
  it('a restored open folder past the first fetch loads by itself', async () => {
    sessionStorage.setItem('swarmws-explorer-state', JSON.stringify({ expandedPaths: ['Knowledge', 'Knowledge/Notes'] }));
    mount();
    await waitFor(() => expect(of('/workspace/tree/expand').map((c) => c.params.path)).toEqual(['Knowledge/Notes']));
  });

  it('has no Working Files card and offers the show-hidden toggle', async () => {
    mount();
    await screen.findByTestId('virtualized-tree');
    expect(screen.queryByTestId('working-files-card')).toBeNull();
    expect(screen.getByTestId('explorer-show-hidden')).toBeTruthy();
  });
});

describe('T8 — each location is standalone', () => {
  it('chips carry no stats; the header shows only the shown location', async () => {
    setLastWorkspaceLocation(REPO.key);
    mount();
    await screen.findByTestId('repo-row-backend');
    const tabs = screen.getByTestId('workspace-locations');
    expect(within(tabs).queryByText(/changed|ago/)).toBeNull();
    const header = screen.getAllByTestId('workspace-location-header')[0];
    expect(within(header).getByText('/Users/me/swarmai')).toBeTruthy();
    expect(await within(header).findByTestId('workspace-changed')).toHaveTextContent('2 changed');
  });

  it('a repo keeps its open folders and filter across a switch; dot entries hidden until shown', async () => {
    setLastWorkspaceLocation(REPO.key);
    mount();
    fireEvent.click(await screen.findByTestId('repo-row-backend'));
    await screen.findByTestId('repo-row-backend/main.py');
    expect(screen.queryByTestId('repo-row-.kiro')).toBeNull();
    fireEvent.click(screen.getByTestId('repo-show-hidden'));
    expect(screen.getByTestId('repo-row-.kiro')).toBeTruthy();
    fireEvent.change(screen.getByTestId('repo-filter'), { target: { value: 'main' } });

    fireEvent.click(screen.getByTestId('workspace-tab-swarmws'));
    await screen.findByTestId('swarmws-pane');
    fireEvent.click(screen.getByTestId(`workspace-tab-${REPO.key}`));
    expect((screen.getByTestId('repo-filter') as HTMLInputElement).value).toBe('main');
    expect(screen.getByTestId('repo-row-backend/main.py')).toBeTruthy();
    expect(of('/workspace/tree/expand')).toHaveLength(1);
  });

  it('one bar holds the locations and what is said of the shown one; "/" goes to its filter', async () => {
    mount();
    await screen.findByTestId('virtualized-tree');
    const bar = screen.getByTestId('workspace-locations').closest('.lk-focus') as HTMLElement;
    for (const id of ['workspace-location-path', 'explorer-search-input', 'workspace-refresh']) expect(within(bar).getByTestId(id)).toBeInTheDocument();
    fireEvent.click(await screen.findByTestId(`workspace-tab-${REPO.key}`));
    await screen.findByTestId('repo-row-backend');
    expect(screen.queryByTestId('explorer-search-input')).toBeNull();
    fireEvent.keyDown(document.body, { key: '/' });
    expect(document.activeElement).toBe(within(bar).getByTestId('repo-filter'));
  });

  it('"N changed" of a repo unfolds what holds a change, hidden folders too, and nothing else', async () => {
    setLastWorkspaceLocation(REPO.key);
    mount();
    await screen.findByTestId('repo-row-backend');
    fireEvent.click(await screen.findByTestId('workspace-changed'));
    expect(await screen.findByTestId('repo-row-backend/main.py')).toBeInTheDocument();
    expect(screen.getByTestId('repo-row-.kiro')).toHaveAttribute('aria-expanded', 'true');
    expect(of('/workspace/tree/expand').map((c) => c.params.path).sort()).toEqual(['.kiro', 'backend']);
  });

  it('a repo row offers no write action', async () => {
    setLastWorkspaceLocation(REPO.key);
    mount();
    fireEvent.contextMenu(await screen.findByTestId('repo-row-AGENTS.md'));
    const menu = screen.getByRole('menu');
    expect(within(menu).getAllByRole('menuitem').map((b) => b.textContent)).toEqual(['Open', 'Copy path']);
  });
});

describe('a file opens beside the page, by one click', () => {
  const viewer = () => screen.queryByTestId('viewer')?.textContent ?? null;
  it('of SwarmWS, whose row is marked; ↑ and ↓ walk the shown pane only', async () => {
    mount();
    const tree = await screen.findByTestId('virtualized-tree');
    fireEvent.click(tree);
    await waitFor(() => expect(viewer()).toBe('Knowledge/a.md'));
    expect(tree.dataset.open).toBe('Knowledge/a.md');
    fireEvent.keyDown(tree, { key: 'ArrowDown' });
    await waitFor(() => expect(viewer()).toBe('Knowledge/b.md'));
    fireEvent.click(await screen.findByTestId(`workspace-tab-${REPO.key}`));
    const row = await screen.findByTestId('repo-row-AGENTS.md');
    fireEvent.keyDown(row, { key: 'ArrowUp' });                 // b.md is not of this pane
    expect(viewer()).toBe('Knowledge/b.md');
  });

  it.each([['its own path', '/Users/me/swarmai/'], ['the linked project', 'Projects/SwarmAI/']])('of a repo, by %s, asked once', async (_n, at) => {
    linked = at;
    setLastWorkspaceLocation(REPO.key);
    mount();
    fireEvent.click(await screen.findByTestId('repo-row-backend'));
    fireEvent.click(await screen.findByTestId('repo-row-backend/main.py'));
    await waitFor(() => expect(viewer()).toBe(`${at}backend/main.py`));
    expect(screen.getByTestId('repo-row-backend/main.py').dataset.open).toBe('true');
    fireEvent.keyDown(screen.getByRole('tree'), { key: 'ArrowDown' });
    await waitFor(() => expect(viewer()).toBe(`${at}AGENTS.md`));
    // the second click of a double click does not close it again
    fireEvent.click(screen.getByTestId('repo-row-AGENTS.md'), { detail: 2 });
    expect(viewer()).toBe(`${at}AGENTS.md`);
    fireEvent.click(screen.getByTestId('repo-row-AGENTS.md'));
    await waitFor(() => expect(viewer()).toBeNull());
    expect(of('/workspace/file/resolve')).toHaveLength(1);
  });
});

describe('the open file and the tree', () => {
  const viewer = () => screen.queryByTestId('viewer')?.textContent ?? null;
  const repo = async () => { setLastWorkspaceLocation(REPO.key); mount(); fireEvent.click(await screen.findByTestId('repo-row-backend')); return screen.findByTestId('repo-row-backend/main.py'); };

  it('of SwarmWS follows a rename or a move, of itself or of a folder above it, and closes when it is in the trash', async () => {
    mount();
    fireEvent.click(await screen.findByTestId('virtualized-tree'));
    await waitFor(() => expect(viewer()).toBe('Knowledge/a.md'));
    act(() => moved('Knowledge/a.m', 'Knowledge/x'));             // another one, whose name begins alike
    expect(viewer()).toBe('Knowledge/a.md');
    act(() => moved('Knowledge/a.md', 'Knowledge/new.md'));
    await waitFor(() => expect(viewer()).toBe('Knowledge/new.md'));
    act(() => moved('Knowledge', 'Old'));
    await waitFor(() => expect(viewer()).toBe('Old/new.md'));
    expect(held('Old')).toBeNull();
    act(() => pageFiles.setDirty('outputs', true));
    expect([held('Old'), held('Old/new.md'), held('Old/new'), held('Knowledge')]).toEqual(['new.md', 'new.md', null, null]);
    act(() => { pageFiles.setDirty('outputs', false); pageFiles.setSide('outputs', 'folded'); });
    act(() => moved('Old/new.md', 'Old/last.md'));
    expect(screen.getByTestId('page-file-rail')).toHaveTextContent('last.md');     // folded away it stays so
    act(() => moved('Old', null));
    expect([viewer(), screen.queryByTestId('page-file-rail')]).toEqual([null, null]);
  });

  it('a folder of a repository unfolded over the open file keeps the selection', async () => {
    fireEvent.click(await repo());
    await waitFor(() => expect(viewer()).toBe('/Users/me/swarmai/backend/main.py'));
    fireEvent.click(screen.getByTestId('repo-row-AGENTS.md'));
    await waitFor(() => expect(viewer()).toBe('/Users/me/swarmai/AGENTS.md'));
    fireEvent.click(screen.getByTestId('repo-row-backend'));                        // folded
    act(() => pageFiles.open('outputs', { path: '/Users/me/swarmai/backend/main.py' }));
    fireEvent.click(screen.getByTestId('repo-row-backend'));
    await screen.findByTestId('repo-row-backend/main.py');
    expect(screen.getByTestId('repo-row-backend').getAttribute('aria-selected')).toBe('true');
  });

  it('"Open" in a menu opens, and never closes the file that is open', async () => {
    mount();
    fireEvent.click(await screen.findByTestId('tree-menu-open'));
    await waitFor(() => expect(viewer()).toBe('Knowledge/a.md'));
    fireEvent.click(screen.getByTestId('tree-menu-open'));
    expect(viewer()).toBe('Knowledge/a.md');
    cleanup(); act(() => pageFiles.reset());
    const row = await repo();
    for (let i = 0; i < 2; i += 1) {
      fireEvent.contextMenu(row);
      await act(async () => { fireEvent.click(screen.getByRole('menuitem', { name: 'Open' })); });
      expect(viewer()).toBe('/Users/me/swarmai/backend/main.py');
    }
  });

  it('↑ and ↓ walk a repository also when SwarmWS was shown before it; the walked file is the selected row', async () => {
    mount();
    await screen.findByTestId('virtualized-tree');
    fireEvent.click(await screen.findByTestId(`workspace-tab-${REPO.key}`));
    fireEvent.click(await screen.findByTestId('repo-row-backend'));
    fireEvent.click(await screen.findByTestId('repo-row-backend/main.py'));
    await waitFor(() => expect(viewer()).toBe('/Users/me/swarmai/backend/main.py'));
    const tree = screen.getByRole('tree');
    fireEvent.keyDown(tree, { key: 'ArrowDown' });
    await waitFor(() => expect(viewer()).toBe('/Users/me/swarmai/AGENTS.md'));
    expect(screen.getByTestId('repo-row-AGENTS.md').getAttribute('aria-selected')).toBe('true');
    // each location walks its own files, also when it is shown again
    fireEvent.click(screen.getByTestId('workspace-tab-swarmws'));
    fireEvent.click(screen.getByTestId('virtualized-tree'));
    await waitFor(() => expect(viewer()).toBe('Knowledge/a.md'));
    fireEvent.keyDown(screen.getByTestId('virtualized-tree'), { key: 'ArrowDown' });
    await waitFor(() => expect(viewer()).toBe('Knowledge/b.md'));
    fireEvent.click(screen.getByTestId(`workspace-tab-${REPO.key}`));
    fireEvent.click(screen.getByTestId('repo-row-backend/main.py'));
    await waitFor(() => expect(viewer()).toBe('/Users/me/swarmai/backend/main.py'));
    fireEvent.keyDown(tree, { key: 'ArrowDown' });
    await waitFor(() => expect(viewer()).toBe('/Users/me/swarmai/AGENTS.md'));
    // another row chosen stays chosen: unfolding a folder does not go back to the open file
    fireEvent.click(screen.getByTestId('repo-row-backend'));
    expect(screen.getByTestId('repo-row-backend').getAttribute('aria-selected')).toBe('true');
  });

  it('two files of a repository clicked before it is known what it is called: the last one is shown', async () => {
    const answers: Array<() => void> = [];
    resolve = (path) => new Promise((r) => { answers.push(() => r({ data: { resolved_path: path.replace('/Users/me/swarmai/', 'Projects/SwarmAI/') } })); });
    fireEvent.click(await repo());
    fireEvent.click(screen.getByTestId('repo-row-AGENTS.md'));
    await act(async () => { answers.reverse().forEach((a) => a()); });
    await waitFor(() => expect(viewer()).toBe('Projects/SwarmAI/AGENTS.md'));
    expect(answers).toHaveLength(1);
  });

  it('when that could not be asked, the next file asks again', async () => {
    resolve = () => Promise.reject(new Error('down'));
    fireEvent.click(await repo());
    await waitFor(() => expect(viewer()).toBe('/Users/me/swarmai/backend/main.py'));
    resolve = null; linked = 'Projects/SwarmAI/';
    fireEvent.click(screen.getByTestId('repo-row-AGENTS.md'));
    await waitFor(() => expect(viewer()).toBe('Projects/SwarmAI/AGENTS.md'));
  });

  it('a file of a linked repository that was open before its tree came is marked in it', async () => {
    linked = 'Projects/SwarmAI/';
    act(() => pageFiles.open('outputs', { path: 'Projects/SwarmAI/AGENTS.md' }));
    setLastWorkspaceLocation(REPO.key);
    mount();
    await waitFor(() => expect(screen.getByTestId('repo-row-AGENTS.md').dataset.open).toBe('true'));
  });

  it('the menu of a row opens by the keyboard, is walked, and gives the focus back; Escape leaves the file open', async () => {
    fireEvent.click(await repo());
    await waitFor(() => expect(viewer()).toBe('/Users/me/swarmai/backend/main.py'));
    const tree = screen.getByRole('tree');
    act(() => tree.focus());
    fireEvent.keyDown(tree, { key: 'F10', shiftKey: true });
    const [open, copy] = screen.getAllByRole('menuitem');
    expect(document.activeElement).toBe(open);
    fireEvent.keyDown(open, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(copy);
    fireEvent.keyDown(copy, { key: 'ArrowDown' });
    expect(document.activeElement).toBe(open);
    expect(viewer()).toBe('/Users/me/swarmai/backend/main.py');
    fireEvent.keyDown(open, { key: 'Escape' });
    expect(screen.queryByRole('menu')).toBeNull();
    expect(document.activeElement).toBe(tree);
    expect(viewer()).toBe('/Users/me/swarmai/backend/main.py');
    fireEvent.keyDown(tree, { key: 'ContextMenu' });
    expect(screen.getByRole('menu')).toBeInTheDocument();
    fireEvent.mouseDown(document.body);
    expect(screen.queryByRole('menu')).toBeNull();
  });
});

describe('T9 — a failing location does not take the others down', () => {
  it('shows the repo error with Retry; SwarmWS still loads', async () => {
    failRepoTree = true;
    setLastWorkspaceLocation(REPO.key);
    mount();
    expect(await screen.findByTestId('repo-load-error')).toBeTruthy();
    fireEvent.click(screen.getByTestId('workspace-tab-swarmws'));
    expect(await screen.findByTestId('swarmws-pane')).toBeTruthy();
    await waitFor(() => expect(of('/workspace/tree').some((c) => c.params.location !== REPO.key)).toBe(true));
  });
});

describe('W1 — a read that never answers ends in Retry, not an endless skeleton', () => {
  it('every Workspace read carries the bound', async () => {
    setLastWorkspaceLocation(REPO.key);
    mount();
    fireEvent.click((await screen.findAllByTestId('repo-row-backend'))[0]);   // + an expand
    fireEvent.click(screen.getByTestId('workspace-tab-swarmws'));
    await screen.findByTestId('virtualized-tree');
    await waitFor(() => expect(of('/workspace/tree/expand').length).toBeGreaterThan(0));
    const urls = new Set(calls.map((c) => c.url));
    expect([...urls].sort()).toEqual(['/workspace/locations', '/workspace/summary', '/workspace/tree', '/workspace/tree/expand']);
    expect(calls.filter((c) => c.timeout !== WORKSPACE_READ_TIMEOUT_MS)).toEqual([]);
  });

  it('reopening on a repo while the location list hangs: skeleton, then the error and Retry', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    hang.add('/workspace/locations');
    setLastWorkspaceLocation(REPO.key);
    mount();
    await act(() => vi.advanceTimersByTimeAsync(WORKSPACE_READ_TIMEOUT_MS - 100));
    expect(screen.getByTestId('workspace-skeleton')).toBeTruthy();
    expect(screen.queryByTestId('workspace-locations-error')).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(200));
    expect(await screen.findByTestId('workspace-locations-error')).toBeTruthy();
    expect(screen.queryByTestId('workspace-skeleton')).toBeNull();
    expect(of('/workspace/locations')).toHaveLength(1);    // not retried by itself
    expect(calls.some((c) => c.url !== '/workspace/locations')).toBe(false);   // SwarmWS not fetched

    hang.clear();
    fireEvent.click(screen.getByTestId('workspace-locations-retry'));
    expect(await screen.findByTestId('repo-row-backend')).toBeTruthy();
    expect(calls.some((c) => c.url === '/workspace/tree' && c.params.location !== REPO.key)).toBe(false);
  });

  it('a hanging repo tree ends in the repo error with Retry', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    hang.add('/workspace/tree');
    setLastWorkspaceLocation(REPO.key);
    mount();
    await screen.findByTestId(`repo-pane-${REPO.key}`);
    await act(() => vi.advanceTimersByTimeAsync(WORKSPACE_READ_TIMEOUT_MS + 100));
    expect(await screen.findByTestId('repo-load-error')).toBeTruthy();
    expect(screen.getByTestId('repo-retry')).toBeTruthy();
  });

  it('a hanging SwarmWS tree ends in the tree error with Retry', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    hang.add('/workspace/tree');
    mount();
    expect(await screen.findByTestId('tree-skeleton')).toBeTruthy();
    await act(() => vi.advanceTimersByTimeAsync(WORKSPACE_READ_TIMEOUT_MS + 100));
    expect(await screen.findByTestId('tree-error-state')).toBeTruthy();
    hang.clear();
    fireEvent.click(screen.getByTestId('tree-error-retry'));
    expect(await screen.findByTestId('virtualized-tree')).toBeTruthy();
  });
});

describe('flattenRows', () => {
  const top = [
    { name: 'src', path: 'src', type: 'directory' as const, children: null },
    { name: '.git2', path: '.git2', type: 'directory' as const, children: null, hidden: true },
  ];
  const kids = new Map([['src', [{ name: 'app.ts', path: 'src/app.ts', type: 'file' as const }]]]);
  it('opens only open folders, drops hidden, filters loaded names with ancestors', () => {
    expect(flattenRows(top, kids, new Set(), new Set(), false, '').map((r) => r.node.path)).toEqual(['src']);
    expect(flattenRows(top, kids, new Set(['src']), new Set(), true, '').map((r) => r.node.path))
      .toEqual(['src', 'src/app.ts', '.git2']);
    expect(flattenRows(top, kids, new Set(), new Set(), false, 'app').map((r) => r.node.path))
      .toEqual(['src', 'src/app.ts']);
  });
});
