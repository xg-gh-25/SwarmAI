/**
 * WorkspaceExplorer — the SwarmWS file tree: its tools (ExplorerHeader) and the trees
 * (VirtualizedTree), as long as their rows, in the scroll of the page. Loading, failed (with a
 * way to try again) and empty are told apart.
 *
 * Its tools stand in the bar of the page (`bar`) and the button that adds files beside the
 * page's title (`addSlot`); without those both are above the tree.
 *
 * The data is ExplorerProvider's, mounted by the SwarmWS pane (WorkspaceOverlay): read when the
 * pane is first shown, on refresh and after a write, never polled.
 */

import { useCallback, useState, type ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { useSearch, useSelection, useTreeData } from '../../contexts/ExplorerContext';
import { folderFor, useAddFiles } from './addFiles';
import ExplorerHeader, { AddFiles } from './ExplorerHeader';
import VirtualizedTree, { type VirtualizedTreeProps } from './VirtualizedTree';
import { OverlayError } from '../layout/OverlayState';

/**
 * Skeleton placeholder for the file tree while loading.
 * Renders 8 pulsing lines with indentation to suggest a tree structure.
 * Widths are deterministic to avoid layout shifts on re-render.
 */
function TreeSkeleton() {
  const lines = [
    { indent: 0, width: '75%' },
    { indent: 0, width: '65%' },
    { indent: 16, width: '80%' },
    { indent: 16, width: '70%' },
    { indent: 32, width: '60%' },
    { indent: 0, width: '85%' },
    { indent: 16, width: '72%' },
    { indent: 0, width: '68%' },
  ];
  return (
    <div className="lk-card p-4 space-y-3" data-testid="tree-skeleton">
      {lines.map((line, i) => (
        <div
          key={i}
          className="h-4 bg-[var(--color-hover)] rounded animate-pulse"
          style={{ marginLeft: line.indent, width: line.width }}
        />
      ))}
    </div>
  );
}

/**
 * Error state with Retry, shown when the tree fetch fails (or times out:
 * WORKSPACE_READ_TIMEOUT_MS). The shared overlay error box, as in the repo panes.
 */
function TreeErrorState({ onRetry }: { onRetry: () => void }) {
  const { t } = useTranslation();
  return (
    <OverlayError message={t('ui.WorkspaceExplorer.loadFailed')} onRetry={onRetry}
      testid="tree-error-state" retryTestid="tree-error-retry" />
  );
}

export interface WorkspaceExplorerProps extends Omit<VirtualizedTreeProps, 'reveal' | 'onRevealed' | 'onMade' | 'showChanged' | 'onAddFiles' | 'onDropFiles'> {
  /** Draws the tools where they belong; `onChanged` unfolds the folders that hold changes. */
  bar?: (tools: ReactNode, onChanged: () => void) => ReactNode;
  /** Where the button that adds files is drawn; null: not there yet. */
  addSlot?: HTMLElement | null;
}

export default function WorkspaceExplorer({ bar, addSlot, active = true, ...tree }: WorkspaceExplorerProps) {
  const { t } = useTranslation();
  const { treeData, isLoading, error, refreshTree } = useTreeData();
  const { selectedPath } = useSelection();
  const { searchQuery, setSearchQuery } = useSearch();
  // what came in last: brought into sight once the tree has it
  const [reveal, setReveal] = useState<{ path: string } | null>(null);
  const [showChanged, setShowChanged] = useState<object | null>(null);
  const show = useCallback((path: string) => {
    setReveal({ path });
    void refreshTree(path.slice(0, Math.max(0, path.lastIndexOf('/'))));
  }, [refreshTree]);
  const onAdded = useCallback((paths: string[]) => show(paths[0]), [show]);
  // a filter unfolds folders of its own and folds them again when it goes: it goes first
  const onChanged = () => {
    if (!searchQuery) { setShowChanged({}); return; }
    setSearchQuery('');
    setTimeout(() => setShowChanged({}));
  };
  const onRevealed = useCallback(() => { setReveal(null); setShowChanged(null); }, []);
  const { pick, drop, busy, input } = useAddFiles(onAdded);
  const add = <AddFiles addTo={folderFor(selectedPath, treeData)} onAdd={pick} adding={busy} />;
  const tools = <ExplorerHeader />;

  return (
    <div data-testid="workspace-explorer">
      {input}
      {bar ? bar(tools, onChanged) : tools}
      {addSlot === undefined ? add : addSlot && active && createPortal(add, addSlot)}

      {isLoading && <TreeSkeleton />}

      {!isLoading && error && <TreeErrorState onRetry={() => { void refreshTree(); }} />}

      {!isLoading && !error && treeData.length === 0 && (
        <p className="lk-card px-4 py-8 text-center text-body text-[var(--color-text-muted)]" data-testid="explorer-empty">{t('ui.WorkspaceExplorer.empty')}</p>
      )}

      {!isLoading && !error && treeData.length > 0 && (
        <VirtualizedTree {...tree} active={active} reveal={reveal} onRevealed={onRevealed} onMade={show} showChanged={showChanged} onAddFiles={pick} onDropFiles={drop} />
      )}
    </div>
  );
}
