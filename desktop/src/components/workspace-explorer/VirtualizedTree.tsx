/* eslint-disable react-refresh/only-export-components */
/**
 * VirtualizedTree — the SwarmWS tree on the Outputs page, by folder: Knowledge and Projects as
 * trees beside each other, the other folders under them, and what SwarmAI itself uses as a quiet
 * tile that opens its own tree.
 *
 * `flattenTree` turns the tree into one list of rows (what is unfolded, sorted, matched) and
 * `partsOf` says which rows stand in which tree. Each tree draws only its rows on screen
 * (./TreeRows) in the page's scroll.
 *
 * Here too: the menu of a row or a section (./FileContextMenu), renaming and making in place,
 * moving by dragging, files of the computer dropped on a folder, following the file that is open
 * beside the page, showing what was just added, and unfolding what git says has changed.
 *
 * @exports VirtualizedTree, flattenTree, partsOf, sortSiblings, failureReason, ROOT_FILES,
 * SYSTEM_NAMES, EXPLORER_SECTIONS, FlattenedRow
 */

import React, { useContext, useEffect, useMemo, useRef, useState, useCallback } from 'react';
import { createPortal } from 'react-dom';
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
import { SectionHeader } from './ZoneSeparator';
import { TreeRows, useKeepInSight, type TreeRowsHandle } from './TreeRows';
import { Section, type Hue } from '../look';
import { Quiet } from '../places/kit';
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

/** What SwarmAI itself uses: under the quiet tile at the end. */
export const SYSTEM_NAMES = new Set(['.context', '.claude', 'config.json', 'proactive_state.json']);

/** Most folders one press of "N changed" unfolds. */
const MAX_UNFOLD = 40;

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
  icon?: string;
  hue?: Hue;
  dimmed?: boolean;
  defaultCollapsed?: boolean;
}

/** The primary sections: Knowledge and Projects. */
export const EXPLORER_SECTIONS: SectionConfig[] = [
  {
    id: 'Knowledge',
    labelKey: 'ui.VirtualizedTree.knowledge',
    paths: ['Knowledge'],
    icon: 'menu_book',
    hue: 0,
  },
  {
    id: 'Projects',
    labelKey: 'ui.VirtualizedTree.projects',
    paths: ['Projects'],
    icon: 'hexagon',
    hue: 1,
  },
];

/** The folder a section stands for; none for System, which is not one. */
const sectionFolder = (id: string) => EXPLORER_SECTIONS.find((s) => s.id === id)?.paths[0];

// ─────────────────────────────────────────────────────────────────────────────
// Types
// ─────────────────────────────────────────────────────────────────────────────

export type FlattenedRow =
  | { kind: 'section-header'; id: string; labelKey: string; childCount: number; isCollapsed: boolean; dimmed?: boolean; defaultCollapsed?: boolean }
  | { kind: 'secondary-label'; labelKey: string }
  | { kind: 'node'; node: TreeNode; depth: number; isMatched: boolean; isExpanded: boolean }
  | { kind: 'creating'; parentPath: string; itemType: 'file' | 'directory'; depth: number };

export interface VirtualizedTreeProps {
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
  /** Something made or renamed here has this path now: read the tree again and show it, which in
   *  a long folder can be far away. Without it the tree is only read again. */
  onMade?: (path: string) => void;
  /** A file that was just added: its folders unfold and it is selected and brought into sight.
   *  `onRevealed`: that is done, or the person went on. */
  reveal?: { path: string } | null;
  onRevealed?: () => void;
  /** "N changed" was pressed (a new object each time): the folders that hold changes unfold, each
   *  once, as far down as they go. */
  showChanged?: object | null;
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
// The rows by where they stand
// ─────────────────────────────────────────────────────────────────────────────

type Head = Extract<FlattenedRow, { kind: 'section-header' }>;
type Leaf = Extract<FlattenedRow, { kind: 'node' | 'creating' }>;
export interface TreeParts {
  /** Knowledge and Projects, their rows from depth 0 */
  sections: Array<{ head: Head; rows: Leaf[] }>;
  /** the other folders, then the root's own files, in two halves by their count */
  other: { count: number; halves: [Leaf[], Leaf[]] };
  system: { head: Head; rows: Leaf[] } | null;
}

export function partsOf(rows: FlattenedRow[]): TreeParts {
  const lead: Leaf[] = [], dirs: Leaf[] = [];
  const sections: TreeParts['sections'] = [];
  let system: TreeParts['system'] = null;
  let to = lead;
  for (const r of rows) {
    if (r.kind === 'secondary-label') to = dirs;
    else if (r.kind === 'section-header') {
      to = [];
      if (sectionFolder(r.id)) sections.push({ head: r, rows: to }); else system = { head: r, rows: to };
    } else to.push(r);
  }
  const all = [...dirs, ...lead];
  const starts = all.flatMap((r, i) => (r.depth === 0 ? [i] : []));
  const half = starts[Math.ceil(starts.length / 2)] ?? all.length;
  return {
    sections: sections.map((x) => ({ ...x, rows: x.rows.map((r) => ({ ...r, depth: r.depth - 1 })) })),
    other: { count: starts.length, halves: [all.slice(0, half), all.slice(half)] },
    system,
  };
}

// ─────────────────────────────────────────────────────────────────────────────
// Row renderer
// ─────────────────────────────────────────────────────────────────────────────

/** What every row of one tree gets. */
interface RowCustomProps {
  rows: Leaf[];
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
  onCreateSubmit: (name: string) => void;
  onCreateCancel: () => void;
}

function RowRenderer(props: { index: number; style: React.CSSProperties } & RowCustomProps) {
  const {
    index, style, rows, selectedPath, renamingPath, dragOverPath,
    toggleExpand, setSelectedPath, onOpenFile, openPath, onContextMenu,
    onRenameSubmit, onRenameCancel, onDragOverPath, onDropOnFolder,
    onCreateSubmit, onCreateCancel,
  } = props;
  const row = rows[index];

  if (!row) return null;

  // ── Creating phantom row ────────────────────────────────────────────
  if (row.kind === 'creating') {
    const iconName = row.itemType === 'directory' ? 'folder' : 'note_add';
    const iconColor = row.itemType === 'directory'
      ? 'var(--color-text-muted)'
      : 'var(--color-text-secondary)';
    return (
      <div
        style={{
          ...style,
          paddingLeft: row.depth * 16 + 8,
          display: 'flex',
          alignItems: 'center',
          gap: '8px',
          paddingRight: '10px',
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
      hasMenu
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

const VirtualizedTree: React.FC<VirtualizedTreeProps> = ({ onOpenFile, onShowFile, onMoved, heldBy, active = true, openPath, reveal, onRevealed, showChanged, onAddFiles, onDropFiles, onFiles, onLeave, onMade }) => {
  const { t } = useTranslation();
  const { treeData, refreshTree } = useTreeData();
  const { expandedPaths, matchedPaths, selectedPath, toggleExpand, setSelectedPath, sortMode, setSortMode } =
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
      // by its button, the row it is in: the button is seen only while the row is pointed at
      const at = e.currentTarget as HTMLElement;
      returnFocusRef.current = at.closest<HTMLElement>('[role="treeitem"]') ?? at;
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
        if (onMade) onMade(newPath); else refreshTree();
      } catch (err) {
        console.error('Rename failed:', err);
        toastCtx?.addToast({
          severity: 'error',
          message: t('ui.VirtualizedTree.renameFailed', { reason: failureReason(err) }),
        });
      }
      setRenamingPath(null);
    },
    [refreshTree, onMade, onMoved, free, toastCtx, t],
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

  // ── New file/folder handlers ───────────────────────────────────────────

  /** The folder something is made in is unfolded: its row, or its section. */
  const unfold = useCallback((path: string) => {
    if (sectionCollapsed[path] && EXPLORER_SECTIONS.some((s) => s.paths.includes(path))) toggleSectionCollapse(path);
    if (!expandedPaths.has(path)) toggleExpand(path);
  }, [expandedPaths, toggleExpand, sectionCollapsed, toggleSectionCollapse]);

  /** Context menu "New File" or "New Folder" → show phantom row. */
  const handleNewFile = useCallback((item: FileTreeItem) => {
    unfold(item.path);
    setCreatingItem({ parentPath: item.path, itemType: 'file' });
  }, [unfold]);

  const handleNewFolder = useCallback((item: FileTreeItem) => {
    unfold(item.path);
    setCreatingItem({ parentPath: item.path, itemType: 'directory' });
  }, [unfold]);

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
        if (onMade) onMade(fullPath); else refreshTree();
      } catch (err) {
        console.error('Create failed:', err);
        toastCtx?.addToast({
          severity: 'error',
          message: t('ui.VirtualizedTree.createFailed', { reason: err instanceof Error ? err.message : t('ui.VirtualizedTree.unknownError') }),
        });
      }
      setCreatingItem(null);
    },
    [creatingItem, refreshTree, onMade, toastCtx, t],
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
      (r) => (r.kind === 'node' ? r.node.path : r.kind === 'section-header' && sectionFolder(r.id)) === creatingItem.parentPath,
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

  const parts = useMemo(() => partsOf(rows), [rows]);
  /** Every tree with its rows, in the order they stand on the page. */
  const trees = useMemo(() => [
    ...parts.sections.map((x) => ({ key: x.head.id, rows: x.rows })),
    ...parts.other.halves.map((half, i) => ({ key: `other-${i}`, rows: half })),
    ...(parts.system ? [{ key: 'System', rows: parts.system.rows }] : []),
  ], [parts]);
  const handles = useRef<Record<string, TreeRowsHandle | null>>({});
  /** Brings the row of a path into sight; false: it is not among the rows. */
  const show = useCallback((path: string): boolean => {
    for (const { key, rows: own } of trees) {
      const index = own.findIndex((r) => r.kind === 'node' && r.node.path === path);
      if (index >= 0) { handles.current[key]?.scrollToRow(index); return true; }
    }
    return false;
  }, [trees]);

  useEffect(() => {
    onFiles?.(trees.flatMap((x) => x.rows.flatMap((r) => (r.kind === 'node' && r.node.type === 'file' ? [r.node.path] : []))));
  }, [trees, onFiles]);

  // The open file is the selected row: ↑ and ↓ walk to files that may be out of sight. Once for
  // each file, when it was opened or this tree is shown again, never because a folder was
  // unfolded. The focus goes with it when it was in the tree (a row that scrolls away is taken
  // out).
  const root = useRef<HTMLDivElement>(null);
  const shown = useRef<string | null>(null);
  useEffect(() => {
    if (!openPath) { shown.current = null; return; }
    if (!active || shown.current === openPath) return;
    shown.current = openPath;
    if (!rows.some((r) => r.kind === 'node' && r.node.path === openPath)) return;
    const el = root.current;
    const held = document.activeElement;
    const mine = !!el && el.contains(held) && held?.tagName !== 'INPUT';
    setSelectedPath(openPath);
    show(openPath);
    if (!mine) return;
    // its row is drawn after the list has scrolled
    let tries = 0;
    const take = () => {
      const row = el.querySelector<HTMLElement>('[role="treeitem"][data-open]');
      if (row) row.focus({ preventScroll: true }); else if ((tries += 1) < 10) requestAnimationFrame(take);
    };
    take();
  }, [openPath, rows, show, setSelectedPath, active]);
  useKeepInSight(root, active ? openPath : null, () => { if (openPath) show(openPath); });

  // What was just added is shown: its section and its folders unfold, each once (a folder the
  // person folds again stays folded; one that was not loaded reads its files then), and when its
  // row is there it is selected and in sight. It ends then, or with the person's own next step
  // in the tree. It waits while another location is shown: the scroll is that one's then.
  const opened = useRef<{ of: object | null; paths: Set<string> }>({ of: null, paths: new Set() });
  useEffect(() => {
    if (!reveal || !active) return;
    const { path } = reveal;
    if (show(path)) {
      setSelectedPath(path);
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
  }, [reveal, active, onRevealed, show, sectionCollapsed, toggleSectionCollapse, expandedPaths, toggleExpand, setSelectedPath]);

  // What git says has changed is unfolded, the changed ones first. A folder that was not loaded
  // is read when it unfolds, so this goes on with each answer.
  const unfolded = useRef<{ of: object | null; paths: Set<string> }>({ of: null, paths: new Set() });
  useEffect(() => {
    if (!showChanged) return;
    if (unfolded.current.of !== showChanged) {
      unfolded.current = { of: showChanged, paths: new Set() };
      setSortMode('git-first');
    }
    const done = unfolded.current.paths;
    const walk = (nodes: TreeNode[]) => nodes.forEach((n) => {
      if (n.type !== 'directory' || !n.gitStatus || n.gitStatus === 'ignored' || SYSTEM_NAMES.has(n.path)) return;
      if (!done.has(n.path) && done.size < MAX_UNFOLD) {
        done.add(n.path);
        if (EXPLORER_SECTIONS.some((s) => s.paths.includes(n.path)) && sectionCollapsed[n.path]) toggleSectionCollapse(n.path);
        if (!expandedPaths.has(n.path)) toggleExpand(n.path);
      }
      if (n.children) walk(n.children);
    });
    walk(treeData);
  }, [showChanged, treeData, expandedPaths, sectionCollapsed, toggleExpand, toggleSectionCollapse, setSortMode]);

  const rowProps = useMemo<Omit<RowCustomProps, 'rows'>>(
    () => ({
      selectedPath, renamingPath, dragOverPath, toggleExpand, setSelectedPath,
      onOpenFile, openPath, onContextMenu: handleContextMenu,
      onRenameSubmit: handleRenameSubmit, onRenameCancel: handleRenameCancel,
      onDragOverPath: setDragOverPath, onDropOnFolder: handleDropOnFolder,
      onCreateSubmit: handleCreateSubmit, onCreateCancel: handleCreateCancel,
    }),
    [selectedPath, renamingPath, dragOverPath, toggleExpand, setSelectedPath, onOpenFile, openPath, handleContextMenu, handleRenameSubmit, handleRenameCancel, handleDropOnFolder, handleCreateSubmit, handleCreateCancel],
  );
  const tree = (key: string, own: Leaf[], label: string) => (
    <TreeRows count={own.length} keyOf={(i) => { const r = own[i]; return r.kind === 'node' ? r.node.path : ':creating'; }}
      Row={RowRenderer} rowProps={{ ...rowProps, rows: own }} label={label} handle={(h) => { handles.current[key] = h; }} />
  );
  const { sections, other, system } = parts;

  return (
    <div ref={root} role="group" aria-label={t('ui.VirtualizedTree.treeLabel')} onPointerDownCapture={reveal || showChanged ? onRevealed : undefined} onKeyDownCapture={reveal || showChanged ? onRevealed : undefined}>
      <div className="lk-half">
        {sections.map(({ head, rows: own }) => {
          const { icon = 'folder', hue = 5 } = EXPLORER_SECTIONS.find((x) => x.id === head.id) ?? {};
          return (
            <section key={head.id}>
              <SectionHeader label={t(head.labelKey)} icon={icon} hue={hue} count={head.childCount} isCollapsed={head.isCollapsed}
                onToggle={() => toggleSectionCollapse(head.id)} onContextMenu={(e) => handleSectionContextMenu(e, head.id)}
                onFiles={(data) => onDropFiles?.(sectionFolder(head.id)!, data)} />
              {!head.isCollapsed && (
                <div className="lk-card ou-tree-card">
                  {own.length ? tree(head.id, own, t(head.labelKey)) : <p className="pl-quiet ou-tree-empty">{t('ui.RepoPane.emptyFolder')}</p>}
                </div>
              )}
            </section>
          );
        })}
      </div>
      {other.count > 0 && (
        <section className="ou-other" data-testid="tree-other">
          <Section title={t('ui.VirtualizedTree.other')} icon="folder" hue={5} count={other.count} />
          <div className="lk-card ou-tree-card ou-tree-two">
            {other.halves.map((half, i) => half.length > 0 && <div key={i}>{tree(`other-${i}`, half, t('ui.VirtualizedTree.other'))}</div>)}
          </div>
        </section>
      )}
      {system && (
        <Quiet testid="tree-quiet" title={t('ui.VirtualizedTree.quiet')} openKey={system.head.isCollapsed ? null : 'system'} onOpenKey={() => toggleSectionCollapse('System')}
          groups={[{ key: 'system', icon: 'settings', label: t(system.head.labelKey), count: system.head.childCount, body: () => (
            <><p className="pl-quiet ou-tree-note">{t('ui.VirtualizedTree.systemNote')}</p>{tree('System', system.rows, t(system.head.labelKey))}</>
          ) }]} />
      )}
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
