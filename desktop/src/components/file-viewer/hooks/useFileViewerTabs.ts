/**
 * useFileViewerTabs — the file the unified FileViewer shows.
 *
 * The viewer shows exactly one file (docs/design/super-canvas-fixing.md C1):
 * `showOnly` makes the list that one file, `closeTab` closes it unless it is dirty,
 * and `clearAll` empties the list, dirty or not — the panel decides about unsaved
 * edits before it switches.
 *
 * Pure React state — no external store. Tab identity is keyed by filePath.
 */

import { useState, useCallback, useMemo } from 'react';
import { classifyFileForViewer } from '../utils/fileViewTypes';
import type { FileViewType } from '../utils/fileViewTypes';

export interface FileTab {
  /** Unique key — identical to filePath. */
  id: string;
  filePath: string;
  fileName: string;
  viewType: FileViewType;
  /** True when the tab has unsaved edits. */
  isDirty: boolean;
}

export interface UseFileViewerTabsReturn {
  activeTab: FileTab | null;
  closeTab: (tabId: string) => void;
  /** The list becomes exactly this file (same path keeps its tab). */
  showOnly: (filePath: string, fileName: string) => void;
  /** Drop the file, dirty included. */
  clearAll: () => void;
  markDirty: (tabId: string, dirty: boolean) => void;
}

export function useFileViewerTabs(): UseFileViewerTabsReturn {
  const [tabs, setTabs] = useState<FileTab[]>([]);
  const [activeTabId, setActiveTabId] = useState<string | null>(null);

  const activeTab = useMemo(
    () => tabs.find((t) => t.id === activeTabId) ?? null,
    [tabs, activeTabId],
  );

  /**
   * Close a tab. If the tab is dirty the call is a no-op (caller is
   * responsible for showing a confirmation dialog first and calling
   * `markDirty(id, false)` before retrying).
   */
  const closeTab = useCallback(
    (tabId: string) => {
      setTabs((prev) => {
        const tab = prev.find((t) => t.id === tabId);
        if (!tab || tab.isDirty) return prev; // caller must confirm first
        setActiveTabId(null);
        return [];
      });
    },
    [],
  );

  const showOnly = useCallback(
    (filePath: string, fileName: string) => {
      setTabs((prev) => {
        const tab: FileTab = prev.find((t) => t.filePath === filePath) ?? {
          id: filePath,
          filePath,
          fileName,
          viewType: classifyFileForViewer(fileName),
          isDirty: false,
        };
        setActiveTabId(tab.id);
        return [tab];
      });
    },
    [],
  );

  const clearAll = useCallback(() => {
    setTabs([]);
    setActiveTabId(null);
  }, []);

  /** Mark (or clear) the dirty flag on a tab. */
  const markDirty = useCallback((tabId: string, dirty: boolean) => {
    setTabs((prev) =>
      prev.map((t) => (t.id === tabId ? { ...t, isDirty: dirty } : t)),
    );
  }, []);

  return { activeTab, closeTab, showOnly, clearAll, markDirty };
}
