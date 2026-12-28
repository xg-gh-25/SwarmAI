/* eslint-disable react-refresh/only-export-components */
/**
 * VirtualizedTree — renders the workspace explorer as a virtualized flat list.
 *
 * This is the core rendering component for the SwarmWS Workspace Explorer.
 * It flattens the hierarchical `TreeNode[]` data into a list of
 * `FlattenedRow` entries, injecting semantic zone separators at the correct
 * positions, and delegates rendering to `react-window` v2 `List` for
 * efficient viewport-only DOM rendering.
 *
 * Key exports:
 * - `VirtualizedTree`   — The main component (default export)
 * - `flattenTree`       — Pure flattening algorithm (exported for property tests)
 * - `ROOT_FILES`        — Root-level file names displayed above zones
 * - `FlattenedRow`      — Discriminated union type for row data
 *
 * Flattening algorithm (semantic zone ordering):
 * 1. Root-level files (system-prompts.md, context-L0.md, context-L1.md) first
 * 2. Zone separator "Shared Knowledge" → Knowledge/ folder and expanded children
 * 3. Zone separator "Active Work" → Projects/ folder and expanded children
 * 4. Remaining top-level directories not assigned to any zone
 * 5. Zone separator "System Settings" → .context/, .claude/, config.json, proactive_state.json
 *
 * Requirements: 10.1, 10.2, 10.3, 11.1, 11.4, 15.1, 15.2, 15.3
 */

import React, { useContext, useEffect, useMemo, useRef, useState, useCallback } from 'react';
import { createPortal } from 'react-dom';
import { List, type ListImperativeAPI } from 'react-window';
import { useTranslation } from 'react-i18next';
import i18next from 'i18next';
import type { TreeNode } from '../../types';
import { DEFAULT_WORKSPACE_ID } from '../../types/workspace-config';
import type { FileTreeItem } from './FileTreeNode';
import { useTreeData, useSelection, CHANGED_GIT_STATUSES } from '../../contexts/ExplorerContext';
import type { SortMode } from '../../contexts/ExplorerContext';
import { toFileTreeItem } from './toFileTreeItem';
import { folderService } from '../../services/workspace';
import { isApiError } from '../../services/api';
import { EXPLORER_ATTACH_FILE, EXPLORER_ASK_ABOUT_FILE } from '../../constants/explorerEvents';
import { ToastContext } from '../../contexts/ToastContext';
import TreeNodeRow, { InlineRenameInput } from './TreeNodeRow';
import ZoneSeparator, { SectionHeader } from './ZoneSeparator';
import FileContextMenu from './FileContextMenu';
import { hasFiles } from '../../hooks/useStrayDrops';
import { takesFiles } from './takesFiles';

// ─────────────────────────────────────────────────────────────────────────────
// Constants
// ─────────────────────────────────────────────────────────────────────────────

/** The reason the backend gave (a governed file's 409, a full disk's 500), not the generic text
 *  for that status. */
export function failureReason(err: unknown): string {
  if (isApiError(err)) {
    const said = (err.response.data as { detail?: unknown } | undefined)?.detail;
    return typeof said === 'string' && said ? said : err.detail || err.message;
  }
  return err instanceof Error ? err.message : i18next.t('ui.VirtualizedTree.unknownError');
}

/** Root-level files displayed above the first zone separator. */
export const ROOT_FILES: string[] = [];

/** System files/directories pinned at explorer bottom — dimmed but fully interactive. */
export const SYSTEM_NAMES = new Set(['.context', '.claude', 'config.json', 'proactive_state.json']);

const ROW_HEIGHT = 32;

// ─────────────────────────────────────────────────────────────────────────────
// 3-Tier Section Configuration
// ─────────────────────────────────────────────────────────────────────────────

/** Configuration for a primary or system section in the explorer. */
export interface SectionConfig {
  /** Stable identity (collapse state, localStorage key `explorer-section-<id>`). */
  id: string;
  /** i18n key of the header text. */
  labelKey: string;
  paths: string[];
  dimmed?: boolean;
  defaultCollapsed?: boolean;
}

/** The primary sections: Knowledge and Projects. */
export const EXPLORER_SECTIONS: SectionConfig[] = [
  {
    id: 'Knowledge',
    labelKey: 'ui.VirtualizedTree.knowledge',
    paths: ['Knowledge'],
  },
  {
    id: 'Projects',
    labelKey: 'ui.VirtualizedTree.projects',
    paths: ['Projects'],
  },
];

/** The folder a section stands for; none for System, which is not one. */
const sectionFolder = (id: string) => EXPLORER_SECTIONS.find((s) => s.id === id)?.paths[0];

// ─────────────────────────────────────────────────────────────────────────────
// Types
// ─────────────────────────────────────────────────────────────────────────────

export type FlattenedRow =
  | { kind: 'zone-separator'; zoneLabelKey: string }
  | { kind: 'section-header'; id: string; labelKey: string; childCount: number; isCollapsed: boolean; dimmed?: boolean; defaultCollapsed?: boolean }
  | { kind: 'secondary-label'; labelKey: string }
  | { kind: 'node'; node: TreeNode; depth: number; isMatched: boolean; isExpanded: boolean }
  | { kind: 'creating'; parentPath: string; itemType: 'file' | 'directory'; depth: number };

export interface VirtualizedTreeProps {
  /** Height of the tree container (from parent layout / AutoSizer). */
  height: number;
  /** Width of the tree container. */
  width: number;
  /** A file was clicked or entered: open, or closed again when it is the open one. */
  onOpenFile?: (path: string) => void;
  /** "Open" was chosen in a file's menu, whether it is open or not. */
  onShowFile?: (path: string) => void;
  /** A file or folder has another path now, or (null) is in the trash. */
  onMoved?: (from: string, to: string | null) => void;
  /** The name of the file whose unsaved edits would be lost if this one moved; null: none. */
  heldBy?: (path: string) => string | null;
  /** It is hidden while another location is shown. */
  active?: boolean;
  /** The file open beside the page. */
  openPath?: string | null;
  /** A file that was just added: its folders unfold and it is selected and brought into sight.
   *  `onRevealed`: that is done, or the person went on. */
  reveal?: { path: string } | null;
  onRevealed?: () => void;
  /** Ask for files of the computer and add them to a folder. */
  onAddFiles?: (folder: string) => void;
  /** Files of the computer were dropped on a folder. */
  onDropFiles?: (folder: string, data: DataTransfer) => void;
  /** The files as they are listed now, each time that changes (↑ and ↓ walk them). */
  onFiles?: (paths: string[]) => void;
  /** The person asked for something that happens in the chat (ask about a file, a terminal). */
  onLeave?: () => void;
}

// ─────────────────────────────────────────────────────────────────────────────
// Context menu state
// ─────────────────────────────────────────────────────────────────────────────

/** State for the right-click context menu rendered via portal. */
export interface ContextMenuState {
  isOpen: boolean;
  x: number;
  y: number;
  item: FileTreeItem | null;
}

// ─────────────────────────────────────────────────────────────────────────────
// Flattening algorithm
// ─────────────────────────────────────────────────────────────────────────────

/** Date prefix pattern: YYYY-MM-DD at the start of a name. */
const DATE_PREFIX_RE = /^\d{4}-\d{2}-\d{2}/;

/**
 * Order a single level of siblings by an explicit SortMode.
 *
 * Invariants held for EVERY non-default mode (Gate-1 R2):
 *  - directories always sort before files (preserves the tree's dir-grouping)
 *  - the sort is stable within-level and never mutates the input array
 *  - path identity is untouched (only ordering changes), so lazy-load + expand
 *    state keep working after a sort
 *
 * 'default' returns the input untouched — the caller keeps its built-in ordering
 * (dirs-first + date-desc for Knowledge/Attachments). An explicit mode REPLACES
 * that built-in ordering (a user's chosen sort wins over the date-desc heuristic).
 *
 * Pure — returns a new array; 'default' returns the same reference.
 */
export function sortSiblings(children: TreeNode[], sortMode: SortMode): TreeNode[] {
  if (sortMode === 'default') return children;
  const dirFirst = (a: TreeNode, b: TreeNode): number =>
    a.type !== b.type ? (a.type === 'directory' ? -1 : 1) : 0;
  const byName = (a: TreeNode, b: TreeNode): number =>
    sortMode === 'name-desc' ? b.name.localeCompare(a.name) : a.name.localeCompare(b.name);
  const isChanged = (n: TreeNode): boolean => !!n.gitStatus && CHANGED_GIT_STATUSES.has(n.gitStatus);

  return [...children].sort((a, b) => {
    const d = dirFirst(a, b);
    if (d !== 0) return d;
    if (sortMode === 'git-first') {
      const ca = isChanged(a), cb = isChanged(b);
      if (ca !== cb) return ca ? -1 : 1; // changed files float up within their group
      return a.name.localeCompare(b.name); // then alphabetical
    }
    return byName(a, b);
  });
}

/** Folders whose children with date-prefixed names should be sorted newest-first. */
const DATE_DESC_ROOTS = new Set(['Knowledge', 'Attachments']);

/** Check if a node's ancestry is under a date-desc root. */
function isUnderDateDescRoot(path: string): boolean {
  const first = path.split('/')[0];
  return DATE_DESC_ROOTS.has(first);
}

/**
 * Recursively flatten a directory node's children into the row list.
 * Only includes children of directories whose path is in `expandedPaths`.
 *
 * When inside Knowledge/ or Attachments/, date-prefixed items are sorted
 * descending (newest first) while preserving dirs-before-files ordering.
 */
function flattenChildren(
  children: TreeNode[],
  depth: number,
  expandedPaths: Set<string>,
  matchedPaths: Set<string>,
  rows: FlattenedRow[],
  sortMode: SortMode = 'default',
): void {
  // An explicit sort mode REPLACES the built-in date-desc heuristic (Gate-1 R2:
  // a user's chosen order wins over the Knowledge/Attachments date-desc default).
  let sorted = children;
  if (sortMode !== 'default') {
    sorted = sortSiblings(children, sortMode);
  } else if (children.length > 0 && isUnderDateDescRoot(children[0].path)) {
    // Default mode: apply date-descending sort for Knowledge/Attachments subdirectories
    const hasDateItems = children.some((c) => DATE_PREFIX_RE.test(c.name));
    if (hasDateItems) {
      sorted = [...children].sort((a, b) => {
        // Dirs before files (preserve backend grouping)
        if (a.type !== b.type) return a.type === 'directory' ? -1 : 1;
        // Both have date prefixes → descending
        const aDate = DATE_PREFIX_RE.test(a.name);
        const bDate = DATE_PREFIX_RE.test(b.name);
        if (aDate && bDate) return b.name.localeCompare(a.name);
        // Date-prefixed items before non-date items
        if (aDate !== bDate) return aDate ? -1 : 1;
        // Fallback: alphabetical ascending
        return a.name.localeCompare(b.name);
      });
    }
  }

  for (const child of sorted) {
    const isExpanded = child.type === 'directory' && expandedPaths.has(child.path);
    rows.push({
      kind: 'node',
      node: child,
      depth,
      isMatched: matchedPaths.has(child.path),
      isExpanded,
    });
    if (isExpanded && child.children) {
      flattenChildren(child.children, depth + 1, expandedPaths, matchedPaths, rows, sortMode);
    }
  }
}

/**
 * Flatten a workspace tree into a list of rows with 3-tier visual hierarchy.
 *
 * Ordering:
 * 1. Root-level files matching ROOT_FILES (in ROOT_FILES order)
 * 2. Any other root-level files not in ROOT_FILES and not section folders
 * 3. Dot-directories (non-system) before primary sections
 * 4. For each PRIMARY section (Knowledge, Projects):
 *    a. section-header row (label, childCount, isCollapsed)
 *    b. If not collapsed: root dir's CHILDREN at depth 0 (skip root dir row itself)
 *    c. Expanded children recursively at depth+1
 * 5. secondary-label "Other" (only if there are secondary dirs)
 * 6. Remaining dirs as normal tree items (Attachments, Services, etc.)
 * 7. section-header for System { dimmed: true, defaultCollapsed: true }
 * 8. System items (.context, .claude, config.json, proactive_state.json)
 *
 * @param treeData          — Top-level nodes from the workspace tree API
 * @param expandedPaths     — Set of directory paths currently expanded
 * @param matchedPaths      — Set of paths matching the current search query
 * @param sectionCollapsed  — Map of section id → collapsed state
 * @returns Ordered array of FlattenedRow entries
 */
export function flattenTree(
  treeData: TreeNode[],
  expandedPaths: Set<string>,
  matchedPaths: Set<string> = new Set(),
  sectionCollapsed: Record<string, boolean> = {},
  sortMode: SortMode = 'default',
): FlattenedRow[] {
  const rows: FlattenedRow[] = [];

  // Build a lookup map for top-level nodes by name for O(1) access
  const topLevelByName = new Map<string, TreeNode>();
  for (const node of treeData) {
    topLevelByName.set(node.name, node);
  }

  // Collect section folder names for exclusion checks
  const sectionFolderNames = new Set<string>();
  for (const section of EXPLORER_SECTIONS) {
    for (const p of section.paths) {
      sectionFolderNames.add(p);
    }
  }
  // Also keep the old zone names set for backward compat
  const zoneFolderNames = sectionFolderNames;
  const rootFileNames = new Set(ROOT_FILES);

  // 1. Root-level files in ROOT_FILES order
  for (const fileName of ROOT_FILES) {
    const node = topLevelByName.get(fileName);
    if (node && node.type === 'file') {
      rows.push({
        kind: 'node',
        node,
        depth: 0,
        isMatched: matchedPaths.has(node.path),
        isExpanded: false,
      });
    }
  }

  // 2. Other root-level files not in ROOT_FILES, not section folders, not system
  for (const node of treeData) {
    if (
      node.type === 'file' &&
      !rootFileNames.has(node.name) &&
      !zoneFolderNames.has(node.name) &&
      !SYSTEM_NAMES.has(node.name)
    ) {
      rows.push({
        kind: 'node',
        node,
        depth: 0,
        isMatched: matchedPaths.has(node.path),
        isExpanded: false,
      });
    }
  }

  // 2b. Dot-directories (non-system) — shown before sections
  for (const node of treeData) {
    if (
      node.type === 'directory' &&
      node.name.startsWith('.') &&
      !zoneFolderNames.has(node.name) &&
      !SYSTEM_NAMES.has(node.name)
    ) {
      const isExpanded = expandedPaths.has(node.path);
      rows.push({
        kind: 'node',
        node,
        depth: 0,
        isMatched: matchedPaths.has(node.path),
        isExpanded,
      });
      if (isExpanded && node.children) {
        flattenChildren(node.children, 1, expandedPaths, matchedPaths, rows, sortMode);
      }
    }
  }

  // 3. Primary sections (Knowledge, Projects)
  for (const section of EXPLORER_SECTIONS) {
    // Find the root directory node for this section
    const rootNode = section.paths.map((p) => topLevelByName.get(p)).find(
      (n) => n && n.type === 'directory',
    );

    const childCount = rootNode?.children?.length ?? 0;
    const isCollapsed = sectionCollapsed[section.id] ?? false;

    rows.push({
      kind: 'section-header',
      id: section.id,
      labelKey: section.labelKey,
      childCount,
      isCollapsed,
      dimmed: section.dimmed,
      defaultCollapsed: section.defaultCollapsed,
    });

    // If not collapsed and root node exists, emit its CHILDREN at depth 1
    // (indented under the section header to show hierarchy)
    if (!isCollapsed && rootNode && rootNode.children) {
      flattenChildren(rootNode.children, 1, expandedPaths, matchedPaths, rows, sortMode);
    }
  }

  // 4. Secondary dirs (Attachments, Services, any other non-zone, non-system, non-dot dirs)
  const secondaryDirs: TreeNode[] = [];
  for (const node of treeData) {
    if (
      node.type === 'directory' &&
      !zoneFolderNames.has(node.name) &&
      !node.name.startsWith('.') &&
      !SYSTEM_NAMES.has(node.name)
    ) {
      secondaryDirs.push(node);
    }
  }

  if (secondaryDirs.length > 0) {
    rows.push({ kind: 'secondary-label', labelKey: 'ui.VirtualizedTree.other' });

    for (const node of secondaryDirs) {
      const isExpanded = expandedPaths.has(node.path);
      rows.push({
        kind: 'node',
        node,
        depth: 0,
        isMatched: matchedPaths.has(node.path),
        isExpanded,
      });
      if (isExpanded && node.children) {
        flattenChildren(node.children, 1, expandedPaths, matchedPaths, rows, sortMode);
      }
    }
  }

  // 5. System section — pinned at the bottom (dimmed, collapsed by default)
  const systemConfig: SectionConfig = {
    id: 'System',
    labelKey: 'ui.VirtualizedTree.system',
    paths: [],
    dimmed: true,
    defaultCollapsed: true,
  };
  const hasSystemItems = treeData.some((n) => SYSTEM_NAMES.has(n.name));
  if (hasSystemItems) {
    const systemNodes = treeData.filter((n) => SYSTEM_NAMES.has(n.name));
    const isSystemCollapsed = sectionCollapsed['System'] ?? systemConfig.defaultCollapsed ?? true;

    rows.push({
      kind: 'section-header',
      id: systemConfig.id,
      labelKey: systemConfig.labelKey,
      childCount: systemNodes.length,
      isCollapsed: isSystemCollapsed,
      dimmed: true,
      defaultCollapsed: true,
    });

    if (!isSystemCollapsed) {
      for (const node of systemNodes) {
        const isExpanded = node.type === 'directory' && expandedPaths.has(node.path);
        rows.push({
          kind: 'node',
          node,
          depth: 0,
          isMatched: matchedPaths.has(node.path),
          isExpanded,
        });
        if (isExpanded && node.children) {
          flattenChildren(node.children, 1, expandedPaths, matchedPaths, rows, sortMode);
        }
      }
    }
  }

  return rows;
}

// ─────────────────────────────────────────────────────────────────────────────
// Row renderer (react-window v2 rowComponent)
// ─────────────────────────────────────────────────────────────────────────────

/** Custom props passed to the row component via List's rowProps. */
interface RowCustomProps {
  rows: FlattenedRow[];
  selectedPath: string | null;
  renamingPath: string | null;
  dragOverPath: string | null;
  toggleExpand: (path: string) => void;
  onSectionToggle: (sectionId: string) => void;
  onSectionContextMenu: (e: React.MouseEvent, sectionId: string) => void;
  onSectionFiles: (folder: string, data: DataTransfer) => void;
  setSelectedPath: (path: string | null) => void;
  onOpenFile?: (path: string) => void;
  openPath?: string | null;
  onContextMenu: (e: React.MouseEvent, node: TreeNode) => void;
  onRenameSubmit: (oldPath: string, newName: string) => void;
  onRenameCancel: () => void;
  onDragOverPath: (path: string | null) => void;
  onDropOnFolder: (targetDirPath: string, e: React.DragEvent) => void;
  onCreateSubmit: (name: string) => void;
  onCreateCancel: () => void;
}

/**
 * Row component for react-window v2 List.
 *
 * Receives `index`, `style`, and `ariaAttributes` from react-window,
 * plus our custom `RowCustomProps` via `rowProps`.
 */
function RowRenderer(props: {
  ariaAttributes: { 'aria-posinset': number; 'aria-setsize': number; role: 'listitem' };
  index: number;
  style: React.CSSProperties;
} & RowCustomProps) {
  const {
    index, style, rows, selectedPath, renamingPath, dragOverPath,
    toggleExpand, setSelectedPath, onOpenFile, openPath, onContextMenu,
    onSectionToggle, onSectionContextMenu, onSectionFiles,
    onRenameSubmit, onRenameCancel, onDragOverPath, onDropOnFolder,
    onCreateSubmit, onCreateCancel,
  } = props;
  const { t } = useTranslation();
  const row = rows[index];

  if (!row) return null;

  if (row.kind === 'zone-separator') {
    return <ZoneSeparator label={t(row.zoneLabelKey)} style={style} />;
  }

  // ── Section header row (3-tier primary/system) ─────────────────────
  if (row.kind === 'section-header') {
    return (
      <SectionHeader
        label={t(row.labelKey)}
        count={row.childCount}
        isCollapsed={row.isCollapsed}
        dimmed={row.dimmed}
        onToggle={() => onSectionToggle(row.id)}
        onContextMenu={(e) => onSectionContextMenu(e, row.id)}
        onFiles={sectionFolder(row.id) ? (data) => onSectionFiles(sectionFolder(row.id)!, data) : undefined}
        style={style}
      />
    );
  }

  // ── Secondary label row (Other) ────────────────────────────────────
  if (row.kind === 'secondary-label') {
    return (
      <div data-testid="secondary-label" className="ou-section" style={style}><span>{t(row.labelKey)}</span></div>
    );
  }

  // ── Creating phantom row ────────────────────────────────────────────
  if (row.kind === 'creating') {
    const iconName = row.itemType === 'directory' ? 'folder' : 'note_add';
    const iconColor = row.itemType === 'directory'
      ? 'var(--color-icon-folder)'
      : 'var(--color-explorer-accent)';
    return (
      <div
        style={{
          ...style,
          paddingLeft: row.depth * 16 + 8,
          display: 'flex',
          alignItems: 'center',
          gap: '4px',
          paddingRight: '12px',
          lineHeight: '32px',
          boxSizing: 'border-box',
        }}
        className="text-body"
      >
        {/* Spacer to align with chevron */}
        <span style={{ width: '16px', flexShrink: 0 }} />
        <span
          className="material-symbols-outlined icon-sm"
          style={{ color: iconColor, flexShrink: 0 }}
        >
          {iconName}
        </span>
        <InlineRenameInput name="" onSubmit={onCreateSubmit} onCancel={onCreateCancel} />
      </div>
    );
  }

  // ── Normal node row ─────────────────────────────────────────────────
  return (
    <NodeRow
      row={row}
      selectedPath={selectedPath}
      renamingPath={renamingPath}
      dragOverPath={dragOverPath}
      toggleExpand={toggleExpand}
      setSelectedPath={setSelectedPath}
      onOpenFile={onOpenFile}
      openPath={openPath}
      onContextMenu={onContextMenu}
      onRenameSubmit={onRenameSubmit}
      onRenameCancel={onRenameCancel}
      onDragOverPath={onDragOverPath}
      onDropOnFolder={onDropOnFolder}
      style={style}
    />
  );
}

/** Extracted node row component — hooks are always called unconditionally here. */
function NodeRow({ row, selectedPath, renamingPath, dragOverPath, toggleExpand, setSelectedPath, onOpenFile, openPath, onContextMenu, onRenameSubmit, onRenameCancel, onDragOverPath, onDropOnFolder, style }: {
  row: Extract<FlattenedRow, { kind: 'node' }>;
  selectedPath: string | null;
  renamingPath: string | null;
  dragOverPath: string | null;
  toggleExpand: (path: string) => void;
  setSelectedPath: (path: string | null) => void;
  onOpenFile?: (path: string) => void;
  openPath?: string | null;
  onContextMenu: (e: React.MouseEvent, node: TreeNode) => void;
  onRenameSubmit: (oldPath: string, newName: string) => void;
  onRenameCancel: () => void;
  onDragOverPath: (path: string | null) => void;
  onDropOnFolder: (targetDirPath: string, e: React.DragEvent) => void;
  style: React.CSSProperties;
}) {
  const { node, depth, isMatched, isExpanded } = row;

  const handleOpen = useCallback(() => onOpenFile?.(node.path), [node.path, onOpenFile]);

  const handleToggle = useCallback(() => toggleExpand(node.path), [toggleExpand, node.path]);
  const handleSelect = useCallback(() => setSelectedPath(node.path), [setSelectedPath, node.path]);
  const handleContextMenu_ = useCallback(
    (e: React.MouseEvent) => onContextMenu(e, node),
    [onContextMenu, node],
  );

  const handleRenameSubmit = useCallback(
    (newName: string) => onRenameSubmit(node.path, newName),
    [onRenameSubmit, node.path],
  );

  // A folder takes a row of this tree (moved) and files of the computer (copied); a file's row
  // takes files for the folder it is in, so a drop between two of them is not lost.
  const isDir = node.type === 'directory';
  const folder = isDir ? node.path : node.path.split('/').slice(0, -1).join('/');
  const handleDragOver = useCallback(
    (e: React.DragEvent) => {
      const outside = hasFiles(e.dataTransfer);
      if (outside ? !takesFiles(folder) : !isDir) return;      // left to the page, which refuses it
      e.preventDefault();
      e.stopPropagation();
      e.dataTransfer.dropEffect = outside ? 'copy' : 'move';
      onDragOverPath(folder);
    },
    [onDragOverPath, folder, isDir],
  );

  const handleDragLeave = useCallback(
    (e: React.DragEvent) => {
      // Only clear if leaving the actual row element (not entering a child)
      if (e.currentTarget.contains(e.relatedTarget as Node)) return;
      onDragOverPath(null);
    },
    [onDragOverPath],
  );

  const handleDrop = useCallback(
    (e: React.DragEvent) => {
      onDragOverPath(null);
      if (hasFiles(e.dataTransfer) ? !takesFiles(folder) : !isDir) return;
      e.preventDefault();
      e.stopPropagation();
      onDropOnFolder(folder, e);
    },
    [onDragOverPath, onDropOnFolder, folder, isDir],
  );

  return (
    <TreeNodeRow
      node={node}
      depth={depth}
      isExpanded={isExpanded}
      isSelected={selectedPath === node.path}
      isMatched={isMatched}
      isRenaming={renamingPath === node.path}
      isDragOver={dragOverPath === node.path}
      onToggle={handleToggle}
      onSelect={handleSelect}
      onContextMenu={handleContextMenu_}
      onOpen={handleOpen}
      isOpen={openPath === node.path}
      onRenameSubmit={handleRenameSubmit}
      onRenameCancel={onRenameCancel}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      style={style}
    />
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Component
// ─────────────────────────────────────────────────────────────────────────────

const VirtualizedTree: React.FC<VirtualizedTreeProps> = ({ height, width, onOpenFile, onShowFile, onMoved, heldBy, active = true, openPath, reveal, onRevealed, onAddFiles, onDropFiles, onFiles, onLeave }) => {
  const { t } = useTranslation();
  const { treeData, refreshTree } = useTreeData();
  const { expandedPaths, matchedPaths, selectedPath, toggleExpand, setSelectedPath, sortMode } =
    useSelection();
  // Safe: useContext returns undefined when ToastProvider is missing (no throw in tests)
  const toastCtx = useContext(ToastContext);

  // ── Section collapse state (persisted in localStorage) ────────────────
  const [sectionCollapsed, setSectionCollapsed] = useState<Record<string, boolean>>(() => {
    const stored: Record<string, boolean> = {};
    try {
      // Primary sections default to expanded, System defaults to collapsed
      for (const section of EXPLORER_SECTIONS) {
        const key = `explorer-section-${section.id}`;
        const val = localStorage.getItem(key);
        stored[section.id] = val !== null ? val === 'true' : (section.defaultCollapsed ?? false);
      }
      // System section
      const sysKey = 'explorer-section-System';
      const sysVal = localStorage.getItem(sysKey);
      stored['System'] = sysVal !== null ? sysVal === 'true' : true;
    } catch {
      // localStorage unavailable (test env) — use defaults
    }
    return stored;
  });

  /** Toggle section collapse and persist to localStorage. */
  const toggleSectionCollapse = useCallback((sectionId: string) => {
    setSectionCollapsed((prev) => {
      const next = { ...prev, [sectionId]: !prev[sectionId] };
      try { localStorage.setItem(`explorer-section-${sectionId}`, String(next[sectionId])); } catch { /* localStorage unavailable */ }
      return next;
    });
  }, []);

  /** Right-click on a section header → open context menu for the root directory. */
  const handleSectionContextMenu = useCallback(
    (e: React.MouseEvent, sectionId: string) => {
      e.preventDefault();
      e.stopPropagation();
      // Find the root dir path for this section
      const section = EXPLORER_SECTIONS.find((s) => s.id === sectionId);
      const rootDirName = section?.paths[0] ?? sectionId;
      returnFocusRef.current = e.currentTarget as HTMLElement;
      setContextMenu({
        isOpen: true,
        x: e.clientX,
        y: e.clientY,
        item: {
          id: rootDirName,
          name: rootDirName,
          type: 'directory',
          path: rootDirName,
          workspaceId: DEFAULT_WORKSPACE_ID,
          workspaceName: 'SwarmWS',
        },
      });
    },
    [],
  );

  // ── Context menu state ──────────────────────────────────────────────────
  const [contextMenu, setContextMenu] = useState<ContextMenuState>({
    isOpen: false,
    x: 0,
    y: 0,
    item: null,
  });

  // ── Rename state ────────────────────────────────────────────────────────
  const [renamingPath, setRenamingPath] = useState<string | null>(null);

  // ── Drag-and-drop state ────────────────────────────────────────────────
  const [dragOverPath, setDragOverPath] = useState<string | null>(null);

  // ── Creating (new file/folder) state ───────────────────────────────────
  const [creatingItem, setCreatingItem] = useState<{
    parentPath: string;
    itemType: 'file' | 'directory';
  } | null>(null);

  /** Ref to the element that had focus when the context menu opened. */
  const returnFocusRef = useRef<HTMLElement | null>(null);

  /** Open the context menu at the cursor position for the given node. */
  const handleContextMenu = useCallback(
    (e: React.MouseEvent, node: TreeNode) => {
      e.preventDefault();
      e.stopPropagation();
      returnFocusRef.current = e.currentTarget as HTMLElement;
      setContextMenu({
        isOpen: true,
        x: e.clientX,
        y: e.clientY,
        item: toFileTreeItem(node),
      });
    },
    [],
  );

  /** Close the context menu and reset state. */
  const closeContextMenu = useCallback(() => {
    setContextMenu({ isOpen: false, x: 0, y: 0, item: null });
  }, []);

  // Close context menu on any scroll event (capture phase catches nested scrolls)
  useEffect(() => {
    if (!contextMenu.isOpen) return;
    const handleScroll = () => closeContextMenu();
    window.addEventListener('scroll', handleScroll, true);
    return () => window.removeEventListener('scroll', handleScroll, true);
  }, [contextMenu.isOpen, closeContextMenu]);

  /** Its place can change; else the person is told what to do first. */
  const free = useCallback((path: string): boolean => {
    const name = heldBy?.(path);
    if (name) toastCtx?.addToast({ severity: 'warning', message: t('ui.VirtualizedTree.unsaved', { name }) });
    return !name;
  }, [heldBy, toastCtx, t]);

  // ── Rename handlers ─────────────────────────────────────────────────────

  /** Context menu "Rename" → activate inline rename on the tree node. */
  const handleRenameRequest = useCallback((item: FileTreeItem) => {
    setRenamingPath(item.path);
  }, []);

  /** Inline input submitted → call backend rename → refresh tree.
   *  On failure, closes the input — the unchanged name in the tree signals
   *  the rename didn't take. User can right-click → Rename to retry. */
  const handleRenameSubmit = useCallback(
    async (oldPath: string, newName: string) => {
      const oldName = oldPath.split('/').pop() ?? '';
      if (newName === oldName || !newName.trim() || !free(oldPath)) {
        setRenamingPath(null);
        return;
      }
      const parentDir = oldPath.includes('/') ? oldPath.substring(0, oldPath.lastIndexOf('/')) : '';
      const newPath = parentDir ? `${parentDir}/${newName}` : newName;
      try {
        await folderService.renameItem(oldPath, newPath);
        onMoved?.(oldPath, newPath);
        refreshTree();
      } catch (err) {
        console.error('Rename failed:', err);
        toastCtx?.addToast({
          severity: 'error',
          message: t('ui.VirtualizedTree.renameFailed', { reason: failureReason(err) }),
        });
      }
      setRenamingPath(null);
    },
    [refreshTree, onMoved, free, toastCtx, t],
  );

  /** Inline input cancelled → clear rename state. */
  const handleRenameCancel = useCallback(() => {
    setRenamingPath(null);
  }, []);

  // ── Delete handler ──────────────────────────────────────────────────────

  /** Delete confirmed in context menu → trash via backend → refresh tree.
   *  Re-throws on failure so FileContextMenu can display the error. */
  const handleDelete = useCallback(
    async (item: FileTreeItem) => {
      const name = heldBy?.(item.path);
      if (name) throw new Error(t('ui.VirtualizedTree.unsaved', { name }));
      await folderService.trashItem(item.path);
      onMoved?.(item.path, null);
      refreshTree();
    },
    [refreshTree, onMoved, heldBy, t],
  );

  // ── Ask Swarm handler ───────────────────────────────────────────────────

  /** "Ask Swarm about this file" → dispatch custom event for ChatPage. */
  const handleAskAbout = useCallback((item: FileTreeItem) => {
    window.dispatchEvent(new CustomEvent(EXPLORER_ASK_ABOUT_FILE, { detail: item }));
    onLeave?.();
  }, [onLeave]);

  /** "Attach to Chat" → dispatch custom event for ChatPage. */
  const handleAttachToChat = useCallback((item: FileTreeItem) => {
    window.dispatchEvent(new CustomEvent(EXPLORER_ATTACH_FILE, { detail: item }));
  }, []);

  // ── Drag-and-drop handlers ──────────────────────────────────────────────

  /** Clear drag-over state on global dragend (e.g. user drops outside tree). */
  useEffect(() => {
    const clear = () => setDragOverPath(null);
    window.addEventListener('dragend', clear);
    return () => window.removeEventListener('dragend', clear);
  }, []);

  /** Handle a drop onto a folder — move the dragged item into it. */
  const handleDropOnFolder = useCallback(
    async (targetDirPath: string, e: React.DragEvent) => {
      const sourcePath = e.dataTransfer.getData('text/x-swarm-tree-path');
      if (!sourcePath) {
        if (hasFiles(e.dataTransfer)) onDropFiles?.(targetDirPath, e.dataTransfer);
        return;
      }

      // Guard: no self-drop, no drop on own parent, no circular move
      const sourceParent = sourcePath.includes('/') ? sourcePath.substring(0, sourcePath.lastIndexOf('/')) : '';
      if (sourcePath === targetDirPath) return;
      if (sourceParent === targetDirPath) return;
      if (targetDirPath.startsWith(sourcePath + '/')) return;
      if (!free(sourcePath)) return;

      try {
        await folderService.moveItem(sourcePath, targetDirPath);
        onMoved?.(sourcePath, `${targetDirPath}/${sourcePath.split('/').pop()}`);
        refreshTree();
      } catch (err) {
        console.error('Move failed:', err);
        toastCtx?.addToast({
          severity: 'error',
          message: t('ui.VirtualizedTree.moveFailed', { reason: failureReason(err) }),
        });
      }
    },
    [refreshTree, onMoved, free, onDropFiles, toastCtx, t],
  );

  const handleSectionFiles = useCallback((folder: string, data: DataTransfer) => onDropFiles?.(folder, data), [onDropFiles]);

  // ── New file/folder handlers ───────────────────────────────────────────

  /** Context menu "New File" or "New Folder" → show phantom row. */
  const handleNewFile = useCallback((item: FileTreeItem) => {
    // Auto-expand the parent directory
    if (!expandedPaths.has(item.path)) {
      toggleExpand(item.path);
    }
    setCreatingItem({ parentPath: item.path, itemType: 'file' });
  }, [expandedPaths, toggleExpand]);

  const handleNewFolder = useCallback((item: FileTreeItem) => {
    if (!expandedPaths.has(item.path)) {
      toggleExpand(item.path);
    }
    setCreatingItem({ parentPath: item.path, itemType: 'directory' });
  }, [expandedPaths, toggleExpand]);

  /** Phantom row inline input submitted → create file or folder. */
  const handleCreateSubmit = useCallback(
    async (name: string) => {
      if (!creatingItem || !name.trim()) {
        setCreatingItem(null);
        return;
      }
      const fullPath = creatingItem.parentPath
        ? `${creatingItem.parentPath}/${name}`
        : name;
      try {
        if (creatingItem.itemType === 'directory') {
          await folderService.createFolder(fullPath);
        } else {
          await folderService.createFile(fullPath);
        }
        refreshTree();
      } catch (err) {
        console.error('Create failed:', err);
        toastCtx?.addToast({
          severity: 'error',
          message: t('ui.VirtualizedTree.createFailed', { reason: err instanceof Error ? err.message : t('ui.VirtualizedTree.unknownError') }),
        });
      }
      setCreatingItem(null);
    },
    [creatingItem, refreshTree, toastCtx, t],
  );

  const handleCreateCancel = useCallback(() => {
    setCreatingItem(null);
  }, []);

  // Flatten tree into rows — recomputed when tree data, expand, or section collapse state changes.
  // If we're creating a new item, inject a phantom row after the parent directory.
  const rows = useMemo(() => {
    const base = flattenTree(treeData, expandedPaths, matchedPaths, sectionCollapsed, sortMode);
    if (!creatingItem) return base;

    // Find the parent directory row and inject phantom after it
    const parentIdx = base.findIndex(
      (r) => r.kind === 'node' && r.node.path === creatingItem.parentPath,
    );
    if (parentIdx === -1) return base;

    const parentRow = base[parentIdx];
    const parentDepth = parentRow.kind === 'node' ? parentRow.depth : 0;
    const phantomRow: FlattenedRow = {
      kind: 'creating',
      parentPath: creatingItem.parentPath,
      itemType: creatingItem.itemType,
      depth: parentDepth + 1,
    };

    // Insert right after the parent (before its children)
    const result = [...base];
    result.splice(parentIdx + 1, 0, phantomRow);
    return result;
  }, [treeData, expandedPaths, matchedPaths, creatingItem, sectionCollapsed, sortMode]);

  useEffect(() => {
    onFiles?.(rows.flatMap((r) => (r.kind === 'node' && r.node.type === 'file' ? [r.node.path] : [])));
  }, [rows, onFiles]);

  // The open file is the selected row: ↑ and ↓ walk to files that may be out of sight. Once for
  // each file, when it was opened or this tree is shown again, never because a folder was
  // unfolded. The focus goes with it when it was in the tree (a row that scrolls away is taken
  // out).
  const listRef = useRef<ListImperativeAPI>(null);
  const shown = useRef<string | null>(null);
  useEffect(() => {
    if (!openPath) { shown.current = null; return; }
    if (!active || !height || shown.current === openPath) return;
    shown.current = openPath;
    const index = rows.findIndex((r) => r.kind === 'node' && r.node.path === openPath);
    if (index < 0) return;
    const el = listRef.current?.element;
    const held = document.activeElement;
    const mine = !!el && el.contains(held) && held?.tagName !== 'INPUT';
    setSelectedPath(openPath);
    listRef.current?.scrollToRow({ index, align: 'auto' });
    if (!mine) return;
    // its row is drawn after the list has scrolled
    let tries = 0;
    const take = () => {
      const row = el.querySelector<HTMLElement>('[role="treeitem"][data-open]');
      if (row) row.focus({ preventScroll: true }); else if ((tries += 1) < 10) requestAnimationFrame(take);
    };
    take();
  }, [openPath, rows, setSelectedPath, active, height]);

  // What was just added is shown: its section and its folders unfold, each once (a folder the
  // person folds again stays folded; one that was not loaded reads its files then), and when its
  // row is there it is selected and in sight. It ends then, or with the person's own next step
  // in the tree.
  const opened = useRef<{ of: object | null; paths: Set<string> }>({ of: null, paths: new Set() });
  useEffect(() => {
    if (!reveal) return;
    const { path } = reveal;
    const index = rows.findIndex((r) => r.kind === 'node' && r.node.path === path);
    if (index >= 0) {
      setSelectedPath(path);
      listRef.current?.scrollToRow({ index, align: 'auto' });
      onRevealed?.();
      return;
    }
    if (opened.current.of !== reveal) opened.current = { of: reveal, paths: new Set() };
    const done = opened.current.paths;
    const [root, ...rest] = path.split('/').slice(0, -1);
    if (sectionCollapsed[root] && !done.has(`section ${root}`)) { done.add(`section ${root}`); toggleSectionCollapse(root); return; }
    const folders = rest.reduce<string[]>((all, p) => [...all, `${all[all.length - 1] ?? root}/${p}`], []);
    const folded = [...(EXPLORER_SECTIONS.some((s) => s.paths.includes(root)) ? [] : [root]), ...folders].find((p) => !expandedPaths.has(p) && !done.has(p));
    if (folded) { done.add(folded); toggleExpand(folded); }
  }, [reveal, onRevealed, rows, sectionCollapsed, toggleSectionCollapse, expandedPaths, toggleExpand, setSelectedPath]);

  // Stable rowProps object for the row renderer
  const rowProps = useMemo<RowCustomProps>(
    () => ({
      rows, selectedPath, renamingPath, dragOverPath, toggleExpand, setSelectedPath,
      onOpenFile, openPath, onContextMenu: handleContextMenu,
      onSectionToggle: toggleSectionCollapse, onSectionContextMenu: handleSectionContextMenu, onSectionFiles: handleSectionFiles,
      onRenameSubmit: handleRenameSubmit, onRenameCancel: handleRenameCancel,
      onDragOverPath: setDragOverPath, onDropOnFolder: handleDropOnFolder,
      onCreateSubmit: handleCreateSubmit, onCreateCancel: handleCreateCancel,
    }),
    [rows, selectedPath, renamingPath, dragOverPath, toggleExpand, setSelectedPath, onOpenFile, openPath, handleContextMenu, toggleSectionCollapse, handleSectionContextMenu, handleSectionFiles, handleRenameSubmit, handleRenameCancel, handleDropOnFolder, handleCreateSubmit, handleCreateCancel],
  );

  return (
    // `contents`: the list is laid out as if this were not there
    <div className="contents" onPointerDownCapture={reveal ? onRevealed : undefined} onKeyDownCapture={reveal ? onRevealed : undefined}>
      <List
        listRef={listRef}
        style={{ height, width, overflow: 'auto' }}
        rowCount={rows.length}
        rowHeight={ROW_HEIGHT}
        rowComponent={RowRenderer}
        rowProps={rowProps}
        role="tree"
        aria-label={t('ui.VirtualizedTree.treeLabel')}
      />
      {contextMenu.isOpen && contextMenu.item && createPortal(
        <FileContextMenu
          item={contextMenu.item}
          x={contextMenu.x}
          y={contextMenu.y}
          onClose={closeContextMenu}
          onOpenFile={(item) => onShowFile?.(item.path)}
          onTerminal={onLeave}
          onAttachToChat={handleAttachToChat}
          onRename={handleRenameRequest}
          onDelete={handleDelete}
          onFileSystemChange={refreshTree}
          onAskAbout={handleAskAbout}
          onAddFiles={onAddFiles && takesFiles(contextMenu.item.path) ? (item) => onAddFiles(item.path) : undefined}
          onNewFile={handleNewFile}
          onNewFolder={handleNewFolder}
          returnFocusRef={returnFocusRef}
        />,
        document.body,
      )}
    </div>
  );
};

export default VirtualizedTree;
