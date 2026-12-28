/**
 * ExplorerHeader: the filter writes the tree's query and Escape empties it (an empty one is
 * left to the page); fold, unfold, sort and show hidden call the tree's own actions.
 */

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import ExplorerHeader from './ExplorerHeader';
import { useTreeData, useSearch, useSelection } from '../../contexts/ExplorerContext';

vi.mock('../../contexts/ExplorerContext', () => ({
  useTreeData: vi.fn(),
  useSearch: vi.fn(),
  useSelection: vi.fn(),
}));

const setSearchQuery = vi.fn();
const collapseAll = vi.fn();
const expandAll = vi.fn();
const setSortMode = vi.fn();

beforeEach(() => {
  vi.clearAllMocks();
  (useTreeData as ReturnType<typeof vi.fn>).mockReturnValue({ refreshTree: vi.fn() });
  (useSearch as ReturnType<typeof vi.fn>).mockReturnValue({ searchQuery: '', setSearchQuery });
  (useSelection as ReturnType<typeof vi.fn>).mockReturnValue({
    collapseAll, expandAll, setSortMode, sortMode: 'default',
  });
});

describe('ExplorerHeader', () => {
  describe('its controls', () => {
    it('renders a search input and calls setSearchQuery on type', () => {
      render(<ExplorerHeader addTo="Attachments" onAdd={vi.fn()} />);
      const input = screen.getByTestId('explorer-search-input');
      fireEvent.change(input, { target: { value: 'daily' } });
      expect(setSearchQuery).toHaveBeenCalledWith('daily');
    });

    it('collapse-all button calls collapseAll', () => {
      render(<ExplorerHeader addTo="Attachments" onAdd={vi.fn()} />);
      fireEvent.click(screen.getByTestId('explorer-collapse-all'));
      expect(collapseAll).toHaveBeenCalledTimes(1);
    });

    it('expand-all button calls expandAll', () => {
      render(<ExplorerHeader addTo="Attachments" onAdd={vi.fn()} />);
      fireEvent.click(screen.getByTestId('explorer-expand-all'));
      expect(expandAll).toHaveBeenCalledTimes(1);
    });

    it('sort button calls setSortMode (cycles off default)', () => {
      render(<ExplorerHeader addTo="Attachments" onAdd={vi.fn()} />);
      fireEvent.click(screen.getByTestId('explorer-sort-toggle'));
      expect(setSortMode).toHaveBeenCalledTimes(1);
      // first click moves off 'default' — never sets 'default' as the immediate next
      expect(setSortMode).not.toHaveBeenCalledWith('default');
    });

    it('Escape empties a filter, and is left to the page when there is none', () => {
      (useSearch as ReturnType<typeof vi.fn>).mockReturnValue({ searchQuery: 'x', setSearchQuery });
      const { unmount } = render(<ExplorerHeader addTo="Attachments" onAdd={vi.fn()} />);
      expect(fireEvent.keyDown(screen.getByTestId('explorer-search-input'), { key: 'Escape' })).toBe(false);
      expect(setSearchQuery).toHaveBeenCalledWith('');
      unmount();
      (useSearch as ReturnType<typeof vi.fn>).mockReturnValue({ searchQuery: '', setSearchQuery });
      render(<ExplorerHeader addTo="Attachments" onAdd={vi.fn()} />);
      expect(fireEvent.keyDown(screen.getByTestId('explorer-search-input'), { key: 'Escape' })).toBe(true);
    });

    it('shows and hides hidden items', () => {
      const setShowHidden = vi.fn();
      (useTreeData as ReturnType<typeof vi.fn>).mockReturnValue({ showHidden: false, setShowHidden });
      render(<ExplorerHeader addTo="Attachments" onAdd={vi.fn()} />);
      fireEvent.click(screen.getByTestId('explorer-show-hidden'));
      expect(setShowHidden).toHaveBeenCalledWith(true);
    });
  });
});
