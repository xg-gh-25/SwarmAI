/**
 * Unit tests for the redesigned WorkspaceExplorer component.
 *
 * Tests the new single-workspace, semantically-zoned explorer that replaced
 * the old multi-workspace file browser. Verifies loading, error, empty, and
 * normal render states, collapsed mode, and confirms old components
 * (SectionNavigation, WorkspaceHeader, OverviewContextCard) are absent.
 *
 * Validates: Requirements 9.3, 9.7
 */

import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, cleanup, fireEvent, waitFor } from '@testing-library/react';
import type { TreeNode } from '../../types';

// ---------- Mocks ----------

const search = vi.hoisted(() => ({ searchQuery: '', setSearchQuery: vi.fn() }));
vi.mock('../../contexts/ExplorerContext', () => ({
  useSelection: () => ({ selectedPath: null }),
  useSearch: () => search,
  useTreeData: vi.fn(),
}));

// Mock VirtualizedTree
vi.mock('./VirtualizedTree', () => ({
  default: ({ showChanged }: { showChanged: object | null }) => <div data-testid="virtualized-tree" data-changed={!!showChanged} />,
}));

// Mock ExplorerHeader
vi.mock('./ExplorerHeader', () => ({
  default: () => <div data-testid="explorer-header">ExplorerHeader</div>,
  AddFiles: () => <button data-testid="add" />,
}));

// ---------- Imports (after mocks) ----------

import WorkspaceExplorer from './WorkspaceExplorer';
import { useTreeData } from '../../contexts/ExplorerContext';

// ---------- Helpers ----------

const mockUseTreeData = useTreeData as ReturnType<typeof vi.fn>;

const SAMPLE_TREE: TreeNode[] = [
  { name: 'system-prompts.md', path: 'system-prompts.md', type: 'file' },
  {
    name: 'Knowledge',
    path: 'Knowledge',
    type: 'directory',
    children: [
      { name: 'Notes', path: 'Knowledge/Notes', type: 'directory' },
    ],
  },
];

function setupMocks(overrides: {
  treeData?: TreeNode[];
  isLoading?: boolean;
  error?: string | null;
} = {}) {
  mockUseTreeData.mockReturnValue({
    treeData: overrides.treeData ?? SAMPLE_TREE,
    isLoading: overrides.isLoading ?? false,
    error: overrides.error ?? null,
    refreshTree: vi.fn(),
  });
}

// ---------- Tests ----------

describe('"N changed"', () => {
  it('takes a filter away first: the filter folds what was unfolded under it when it goes', async () => {
    setupMocks();
    search.searchQuery = 'notes';
    render(<WorkspaceExplorer onOpenFile={vi.fn()} bar={(_tools, onChanged) => <button data-testid="changed" onClick={onChanged} />} />);
    fireEvent.click(screen.getByTestId('changed'));
    expect(search.setSearchQuery).toHaveBeenCalledWith('');
    expect(screen.getByTestId('virtualized-tree').dataset.changed).toBe('false');
    await waitFor(() => expect(screen.getByTestId('virtualized-tree').dataset.changed).toBe('true'));
    search.searchQuery = '';
  });
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe('WorkspaceExplorer', () => {
  beforeEach(() => {
    setupMocks();
  });

  it('renders TreeSkeleton when isLoading is true', () => {
    setupMocks({ isLoading: true, treeData: [] });
    render(<WorkspaceExplorer />);
    expect(screen.getByTestId('tree-skeleton')).toBeInTheDocument();
  });

  it('renders TreeErrorState with retry button when error is set', () => {
    setupMocks({ error: 'Network error' });
    render(<WorkspaceExplorer />);
    expect(screen.getByTestId('tree-error-state')).toBeInTheDocument();
    expect(screen.getByText('Failed to load file tree')).toBeInTheDocument();
    expect(screen.getByText('Retry')).toBeInTheDocument();
  });

  it('renders empty state when treeData is empty and not loading', () => {
    setupMocks({ treeData: [] });
    render(<WorkspaceExplorer />);
    expect(screen.getByText(/SwarmWS is empty/)).toBeInTheDocument();
  });

  it('renders ExplorerHeader when not loading and has data', () => {
    render(<WorkspaceExplorer />);
    expect(screen.getByTestId('explorer-header')).toBeInTheDocument();
  });

  it('renders VirtualizedTree when data is present', () => {
    render(<WorkspaceExplorer />);
    expect(screen.getByTestId('virtualized-tree')).toBeInTheDocument();
  });

  it('does NOT render old components (SectionNavigation, WorkspaceHeader, OverviewContextCard)', () => {
    render(<WorkspaceExplorer />);
    // Old components should be completely absent from the DOM
    expect(screen.queryByTestId('section-header-signals')).not.toBeInTheDocument();
    expect(screen.queryByTestId('workspace-selector')).not.toBeInTheDocument();
    expect(screen.queryByTestId('scope-toggle-global')).not.toBeInTheDocument();
    expect(screen.queryByText('No workspace context set')).not.toBeInTheDocument();
    expect(screen.queryByText('+ Add Context')).not.toBeInTheDocument();
    expect(screen.queryByTestId('new-workspace-button')).not.toBeInTheDocument();
    expect(screen.queryByTestId('show-archived-toggle')).not.toBeInTheDocument();
  });

  it('is as long as its trees: no height, width or scroll of its own', () => {
    render(<WorkspaceExplorer />);
    const root = screen.getByTestId('workspace-explorer');
    expect(root.className).toBe('');
    expect(root.style.cssText).toBe('');
  });

  it('draws its tools where the page has its bar, and the adding button beside the title while it is the one shown', () => {
    const slot = document.body.appendChild(document.createElement('div'));
    const bar = (tools: React.ReactNode) => <nav data-testid="bar">{tools}</nav>;
    const { rerender } = render(<WorkspaceExplorer bar={bar} addSlot={slot} />);
    expect(screen.getByTestId('bar')).toContainElement(screen.getByTestId('explorer-header'));
    expect(slot).toContainElement(screen.getByTestId('add'));
    rerender(<WorkspaceExplorer bar={bar} addSlot={slot} active={false} />);
    expect(screen.queryByTestId('add')).toBeNull();
    rerender(<WorkspaceExplorer bar={bar} addSlot={null} />);
    expect(screen.queryByTestId('add')).toBeNull();
    slot.remove();
  });
});
