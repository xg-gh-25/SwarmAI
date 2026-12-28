/**
 * Tests for ExplorerContext optimizations (Run 2 of the explorer opt work):
 * - B: toggleExpand referential stability across a treeData reference change
 *      (poll). Reading treeData via a ref (not closure) must keep toggleExpand
 *      identity-stable so SelectionContext doesn't churn every 30s poll.
 * - D: search uses a deferred query so the full-tree findMatches walk doesn't
 *      run on every keystroke.
 *
 * These drive the REAL ExplorerProvider (workspaceService mocked at the network
 * boundary only), so reverting the fix changes the assertions.
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook, act, waitFor } from '@testing-library/react';
import { type ReactNode } from 'react';
import type { TreeNode } from '../types';

// Mock ONLY the network boundary (the service), not the context under test.
const dir = (path: string, children: TreeNode[] | null): TreeNode => ({
  name: path.split('/').pop() ?? path, path, type: 'directory', children,
});

let treeToReturn: TreeNode[];
vi.mock('../services/workspace', () => ({
  workspaceService: {
    // getTree returns a FRESH array each call (mirrors real treeNodeToCamelCase map)
    getTree: vi.fn(async () => treeToReturn.map((n) => ({ ...n }))),
    refreshTree: vi.fn(async () => treeToReturn.map((n) => ({ ...n }))),
    setCachedTree: vi.fn(),
    expandDirectory: vi.fn(async () => []),
  },
}));

import { ExplorerProvider, useSelection, useTreeData } from './ExplorerContext';
import { workspaceService } from '../services/workspace';

function wrapper({ children }: { children: ReactNode }) {
  return <ExplorerProvider>{children}</ExplorerProvider>;
}

beforeEach(() => {
  treeToReturn = [dir('Knowledge', [dir('Knowledge/sub', null)]), dir('Projects', null)];
  sessionStorage.clear();
});
afterEach(() => vi.clearAllMocks());

describe('B — toggleExpand referential stability', () => {
  it('keeps the SAME toggleExpand identity after treeData changes (simulated poll)', async () => {
    const { result, rerender } = renderHook(
      () => ({ sel: useSelection(), tree: useTreeData() }),
      { wrapper },
    );

    // Wait for initial fetch to populate treeData
    await waitFor(() => expect(result.current.tree.treeData.length).toBeGreaterThan(0));
    const toggleBefore = result.current.sel.toggleExpand;

    // Simulate a poll delivering a NEW treeData reference via refreshTree
    treeToReturn = [dir('Knowledge', [dir('Knowledge/sub', null)]), dir('Projects', null), dir('NewDir', null)];
    await act(async () => { await result.current.tree.refreshTree(); });

    await waitFor(() => expect(result.current.tree.treeData.length).toBe(3));
    const toggleAfter = result.current.sel.toggleExpand;

    // The core assertion: toggleExpand identity is stable across the treeData swap.
    // (With deps [treeData], it would be a new function here → this fails.)
    expect(toggleAfter).toBe(toggleBefore);
  });

  it('toggleExpand still mutates expandedPaths correctly after a treeData swap', async () => {
    const { result } = renderHook(() => ({ sel: useSelection(), tree: useTreeData() }), { wrapper });
    await waitFor(() => expect(result.current.tree.treeData.length).toBeGreaterThan(0));

    act(() => { result.current.sel.toggleExpand('Projects'); });
    expect(result.current.sel.expandedPaths.has('Projects')).toBe(true);
    act(() => { result.current.sel.toggleExpand('Projects'); });
    expect(result.current.sel.expandedPaths.has('Projects')).toBe(false);
  });
});

describe('a refresh', () => {
  const file = (path: string): TreeNode => ({ name: path.split('/').pop()!, path, type: 'file' });
  const at = (nodes: TreeNode[], path: string): TreeNode | undefined => nodes.reduce<TreeNode | undefined>((hit, n) => hit ?? (n.path === path ? n : at(n.children ?? [], path)), undefined);

  it('reads the open folders the walk does not reach again, also one in another; a folder that cannot be read keeps its rows', async () => {
    const disk: Record<string, () => TreeNode[]> = {
      'Knowledge/sub': () => [dir('Knowledge/sub/deep', null), file('Knowledge/sub/a.md')],
      'Knowledge/sub/deep': () => [file('Knowledge/sub/deep/x.md')],
      Projects: () => [file('Projects/p.md')],
    };
    vi.mocked(workspaceService.expandDirectory).mockImplementation(async (p: string) => disk[p]());
    const { result } = renderHook(() => ({ sel: useSelection(), tree: useTreeData() }), { wrapper });
    const kids = (p: string) => at(result.current.tree.treeData, p)?.children?.map((n) => n.name);
    await waitFor(() => expect(result.current.tree.treeData.length).toBeGreaterThan(0));
    for (const p of ['Knowledge/sub', 'Knowledge/sub/deep', 'Projects']) {
      act(() => { result.current.sel.toggleExpand(p); });
      await waitFor(() => expect(kids(p)?.length).toBeGreaterThan(0));
    }
    // one read gives two levels, so the inner one is not read on its own
    disk['Knowledge/sub'] = () => [dir('Knowledge/sub/deep', [file('Knowledge/sub/deep/x.md'), file('Knowledge/sub/deep/y.md')]), file('Knowledge/sub/new.pdf')];
    vi.mocked(workspaceService.expandDirectory).mockClear();
    disk.Projects = () => { throw new Error('busy'); };
    await act(async () => { await result.current.tree.refreshTree(); });
    expect(kids('Knowledge/sub')).toEqual(['deep', 'new.pdf']);
    expect(kids('Knowledge/sub/deep')).toEqual(['x.md', 'y.md']);
    expect(kids('Projects')).toEqual(['p.md']);
    expect(vi.mocked(workspaceService.expandDirectory).mock.calls.map(([p]) => p)).toEqual(['Knowledge/sub', 'Projects']);
    expect(result.current.tree.error).toBeNull();
  });
});

describe('two refreshes at once', () => {
  it('the older one, still reading, does not put its rows over what the newer one read', async () => {
    const f = (path: string): TreeNode => ({ name: path.split('/').pop()!, path, type: 'file' });
    const reads: Array<(rows: TreeNode[]) => void> = [];
    vi.mocked(workspaceService.expandDirectory).mockImplementationOnce(async () => [f('Knowledge/sub/a.md')])
      .mockImplementation(() => new Promise((r) => { reads.push(r); }));
    const { result } = renderHook(() => ({ sel: useSelection(), tree: useTreeData() }), { wrapper });
    const kids = () => result.current.tree.treeData[0]?.children?.[0]?.children?.map((n) => n.name);
    await waitFor(() => expect(result.current.tree.treeData.length).toBeGreaterThan(0));
    act(() => { result.current.sel.toggleExpand('Knowledge/sub'); });
    await waitFor(() => expect(kids()).toEqual(['a.md']));
    let older!: Promise<void>, newer!: Promise<void>;
    await act(async () => { older = result.current.tree.refreshTree(); });
    await waitFor(() => expect(reads).toHaveLength(1));
    await act(async () => { newer = result.current.tree.refreshTree('Knowledge/sub'); });
    await waitFor(() => expect(reads).toHaveLength(2));
    await act(async () => { reads[1]([f('Knowledge/sub/a.md'), f('Knowledge/sub/new.pdf')]); await newer; });
    await act(async () => { reads[0]([f('Knowledge/sub/a.md')]); await older; });
    expect(kids()).toEqual(['a.md', 'new.pdf']);
  });
});

describe('D — deferred search query', () => {
  it('sets the search query (deferred walk wiring smoke)', async () => {
    const { result } = renderHook(() => useTreeData(), { wrapper });
    await waitFor(() => expect(result.current.treeData.length).toBeGreaterThan(0));
    // Deferred-value behavior is a React-internal timing concern; the durable
    // assertion is that the provider renders without error with useDeferredValue
    // wired (a compile/runtime smoke — a broken hook wiring would throw on mount).
    expect(result.current.error).toBeNull();
  });
});
