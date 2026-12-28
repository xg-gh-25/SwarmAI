/**
 * WorkspaceExplorer — the SwarmWS file tree: its tools (ExplorerHeader) and the virtualized,
 * zoned tree (VirtualizedTree) at the size of the space it has. Loading, failed (with a way
 * to try again) and empty are told apart.
 *
 * The data is ExplorerProvider's, mounted by the SwarmWS pane (WorkspaceOverlay): read when the
 * pane is first shown, on refresh and after a write, never polled.
 */

import { useCallback, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { AutoSizer } from 'react-virtualized-auto-sizer';
import { useSelection, useTreeData } from '../../contexts/ExplorerContext';
import { folderFor, useAddFiles } from './addFiles';
import ExplorerHeader from './ExplorerHeader';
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
    <div className="p-3 space-y-2" data-testid="tree-skeleton">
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

export default function WorkspaceExplorer(tree: Omit<VirtualizedTreeProps, 'height' | 'width' | 'reveal' | 'onRevealed' | 'onAddFiles' | 'onDropFiles'>) {
  const { t } = useTranslation();
  const { treeData, isLoading, error, refreshTree } = useTreeData();
  const { selectedPath } = useSelection();
  // what came in last: brought into sight once the tree has it
  const [reveal, setReveal] = useState<{ path: string } | null>(null);
  const onAdded = useCallback((paths: string[]) => {
    setReveal({ path: paths[0] });
    void refreshTree(paths[0].slice(0, paths[0].lastIndexOf('/')));
  }, [refreshTree]);
  const onRevealed = useCallback(() => setReveal(null), []);
  const { pick, drop, busy, input } = useAddFiles(onAdded);

  return (
    <div
      className="relative h-full w-full flex flex-col"
      data-testid="workspace-explorer"
    >
      {input}
      <ExplorerHeader addTo={folderFor(selectedPath, treeData)} onAdd={pick} adding={busy} />

      {/* Tree content area — fills remaining vertical space.
          min-h-0 is CRITICAL: without it, flex items default to min-height:auto
          which means the content won't shrink below its intrinsic size, causing
          overflow instead of scroll within react-window. */}
      <div className="flex-1 overflow-hidden min-h-0">
        {isLoading && <TreeSkeleton />}

        {!isLoading && error && <TreeErrorState onRetry={() => { void refreshTree(); }} />}

        {!isLoading && !error && treeData.length === 0 && (
          <div
            className="flex items-center justify-center h-full px-4 text-center text-body text-[var(--color-text-muted)]"
            data-testid="explorer-empty"
          >
            {t('ui.WorkspaceExplorer.empty')}
          </div>
        )}

        {!isLoading && !error && treeData.length > 0 && (
          // height 0 is drawn too: refusing it would leave the space at 0 for good
          <AutoSizer renderProp={({ height, width }) => (height === undefined || width === undefined ? null
            : <VirtualizedTree {...tree} reveal={reveal} onRevealed={onRevealed} onAddFiles={pick} onDropFiles={drop} height={height} width={width} />)} />
        )}
      </div>
    </div>
  );
}
