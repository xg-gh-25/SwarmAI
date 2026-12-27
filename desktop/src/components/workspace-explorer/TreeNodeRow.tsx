/**
 * TreeNodeRow — renders a single tree node row inside the virtualized explorer list.
 *
 * This component is the leaf renderer for `VirtualizedTree`. It receives its
 * position and dimensions from `react-window` via the `style` prop and all
 * semantic data via explicit props (no context subscriptions — the parent
 * `VirtualizedTree` reads context and passes values down).
 *
 * Key exports:
 * - `TreeNodeRow`          — The memoised row component
 * - `TreeNodeRowProps`     — Prop interface consumed by `VirtualizedTree`
 *
 * Visual behaviour:
 * - Depth-based indentation (depth × 16 px) with optional indent guides
 * - Font-weight 500 at depth 0, 400 at depth 1+
 * - System-managed items show a lock badge and muted text; no CRUD actions
 * - User-managed items show accent colour on hover and CRUD icons on hover
 * - Search-matched rows get a highlight background
 * - Selected rows get a primary-colour background at 20 % opacity
 * - Chevron rotates with a 150 ms CSS transition
 * - Full ARIA tree-item attributes for accessibility
 *
 * Requirements: 11.2, 11.3, 14.1, 14.2, 14.4, 14.5, 14.6
 */

import React, { useCallback, useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import type { TreeNode } from '../../types';
import type { FileTreeItem } from './FileTreeNode';
import { fileTypeBadge, gitStatusColor, gitStatusBadge } from '../../utils/fileUtils';
import { FileTypeIcon } from '../common/FileTypeIcon';
import { SYSTEM_NAMES } from './VirtualizedTree';

/* ------------------------------------------------------------------ */
/*  Props                                                              */
/* ------------------------------------------------------------------ */

export interface TreeNodeRowProps {
  node: TreeNode;
  depth: number;
  isExpanded: boolean;
  isSelected: boolean;
  isMatched: boolean;
  /** Whether this node is currently in inline rename mode. */
  isRenaming?: boolean;
  /** Whether this directory node is currently a drag-over target. */
  isDragOver?: boolean;
  onToggle: () => void;
  onSelect: () => void;
  onContextMenu: (e: React.MouseEvent) => void;
  onDoubleClick?: () => void;
  /** Opens a file by one click, or Enter. Without it a click only selects. */
  onOpen?: () => void;
  /** Its file is open beside the page. */
  isOpen?: boolean;
  /** Called when inline rename is submitted with the new name. */
  onRenameSubmit?: (newName: string) => void;
  /** Called when inline rename is cancelled. */
  onRenameCancel?: () => void;
  /** Called when a file/folder is dragged over this directory. */
  onDragOver?: (e: React.DragEvent) => void;
  /** Called when drag leaves this directory. */
  onDragLeave?: (e: React.DragEvent) => void;
  /** Called when a file/folder is dropped on this directory. */
  onDrop?: (e: React.DragEvent) => void;
  /** Positioning style injected by react-window (top, height, position). */
  style: React.CSSProperties;
  /** Force this row into the dimmed (hidden/infra) visual style regardless of its
   *  name. Lets a caller (e.g. Brain Hub's full-tree browse) SHOW infra files
   *  (.db/.lock/-archive.md) but muted, WITHOUT widening the shared HIDDEN_PATTERNS
   *  set that the Workspace Explorer also consumes. Default undefined = unchanged. */
  forceDim?: boolean;
  /** The row Tab stops at; without it, the selected one. */
  tabStop?: boolean;
}

/* ------------------------------------------------------------------ */
/*  Helpers                                                            */
/* ------------------------------------------------------------------ */

const INDENT_PX = 16;
const CHEVRON_TRANSITION = 'transform 150ms ease';

/** Common hidden / generated file patterns that should appear dimmed. */
const HIDDEN_PATTERNS = [
  /^\./, // dotfiles: .gitignore, .env, .DS_Store, .eslintrc, etc.
  /^__/, // __pycache__, __tests__ (convention-based)
  /\.lock$/, // package-lock.json, yarn.lock, etc.
  /\.map$/, // source maps
  /\.d\.ts$/, // type declaration files
];

/** Returns true if the file/folder name matches a hidden/generated pattern. */
function isHiddenNode(name: string): boolean {
  return HIDDEN_PATTERNS.some((re) => re.test(name));
}



/* ------------------------------------------------------------------ */
/*  Inline rename input                                                */
/* ------------------------------------------------------------------ */

/** Inline text input for renaming a file/folder in the tree. */
export function InlineRenameInput({
  name,
  onSubmit,
  onCancel,
}: {
  name: string;
  onSubmit?: (newName: string) => void;
  onCancel?: () => void;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  // Guard against double-fire: onBlur + Enter keydown race (Enter fires
  // keydown which calls submit, then focus leaves which fires onBlur again).
  const submittedRef = useRef(false);

  // Auto-focus and select name (without extension for files)
  useEffect(() => {
    const el = inputRef.current;
    if (!el) return;
    el.focus();
    const dotIndex = name.lastIndexOf('.');
    if (dotIndex > 0) {
      el.setSelectionRange(0, dotIndex);
    } else {
      el.select();
    }
  }, [name]);

  const submit = useCallback(() => {
    if (submittedRef.current) return;
    const newName = inputRef.current?.value.trim() ?? '';
    // Validate illegal filename characters and reserved names
    if (newName && newName !== name) {
      if (/[/:\\\0\x01-\x1f\x7f]/.test(newName) || newName === '.' || newName === '..') { // eslint-disable-line no-control-regex -- intentional: detect invalid filename chars
        // Shake the input briefly to signal invalid name, then let user retry
        inputRef.current?.classList.add('animate-shake');
        setTimeout(() => inputRef.current?.classList.remove('animate-shake'), 300);
        return;
      }
      submittedRef.current = true;
      onSubmit?.(newName);
    } else {
      onCancel?.();
    }
  }, [name, onSubmit, onCancel]);

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      e.stopPropagation(); // Prevent tree keyboard navigation
      if (e.key === 'Enter') {
        e.preventDefault();
        submit();
      } else if (e.key === 'Escape') {
        e.preventDefault();
        onCancel?.();
      }
    },
    [submit, onCancel],
  );

  return (
    <input
      ref={inputRef}
      defaultValue={name}
      onBlur={submit}
      onKeyDown={handleKeyDown}
      onClick={(e) => e.stopPropagation()}
      onDoubleClick={(e) => e.stopPropagation()}
      className="text-body"
      style={{
        flex: 1,
        minWidth: 0,
        lineHeight: '20px',
        padding: '1px 4px',
        border: '1px solid var(--color-primary)',
        borderRadius: '3px',
        background: 'var(--color-card)',
        color: 'var(--color-text)',
        outline: 'none',
        fontFamily: 'inherit',
      }}
      data-testid="inline-rename-input"
    />
  );
}

/* ------------------------------------------------------------------ */
/*  Component                                                          */
/* ------------------------------------------------------------------ */

const TreeNodeRow: React.FC<TreeNodeRowProps> = React.memo(function TreeNodeRow({
  node,
  depth,
  isExpanded,
  isSelected,
  isMatched,
  isRenaming,
  isDragOver,
  onToggle,
  onSelect,
  onContextMenu,
  onDoubleClick,
  onOpen,
  isOpen,
  onRenameSubmit,
  onRenameCancel,
  onDragOver,
  onDragLeave,
  onDrop,
  style,
  forceDim,
  tabStop = isSelected,
}) {
  const { t } = useTranslation();
  const isDirectory = node.type === 'directory';

  /* ---- drag handler ---- */

  const handleDragStart = useCallback((e: React.DragEvent) => {
    const payload: FileTreeItem = {
      id: node.path,
      name: node.name,
      type: node.type as 'file' | 'directory',
      path: node.path,
      workspaceId: '',
      workspaceName: '',
      gitStatus: node.gitStatus,
    };
    e.dataTransfer.setData('application/json', JSON.stringify(payload));
    // Also set a custom type for tree-internal moves
    e.dataTransfer.setData('text/x-swarm-tree-path', node.path);
    e.dataTransfer.effectAllowed = 'move';

    // Custom drag ghost using textContent (not innerHTML) to prevent XSS
    const ghost = document.createElement('div');
    ghost.style.cssText = 'display:flex;align-items:center;gap:6px;padding:4px 10px;' +
      'background:var(--color-card);border:1px solid var(--color-border);' +
      'border-radius:6px;font-size:13px;color:var(--color-text);' +
      'position:absolute;top:-1000px;';
    const iconSpan = document.createElement('span');
    if (node.type === 'directory') {
      iconSpan.className = 'material-symbols-outlined icon-sm';
      iconSpan.textContent = 'folder';
    } else {
      const b = fileTypeBadge(node.name);
      iconSpan.className = 'file-badge file-badge-sm';
      iconSpan.style.setProperty('--fb', b.color);
      iconSpan.textContent = b.label;
    }
    ghost.appendChild(iconSpan);
    ghost.appendChild(document.createTextNode(node.name));
    document.body.appendChild(ghost);
    e.dataTransfer.setDragImage(ghost, 0, 0);
    requestAnimationFrame(() => document.body.removeChild(ghost));
  }, [node]);  

  /* ---- event handlers ---- */

  const handleClick = useCallback(
    (e: React.MouseEvent) => {
      e.stopPropagation();
      if (isDirectory) onToggle();
      // the second click of a double click would close it again
      else if (e.detail < 2) onOpen?.();
      onSelect();
    },
    [isDirectory, onToggle, onOpen, onSelect],
  );

  const handleDoubleClick = useCallback(
    (e: React.MouseEvent) => {
      e.stopPropagation();
      onDoubleClick?.();
    },
    [onDoubleClick],
  );

  const handleContextMenu = useCallback(
    (e: React.MouseEvent) => {
      e.preventDefault();
      e.stopPropagation();
      onContextMenu(e);
    },
    [onContextMenu],
  );

  const handleKeyDown = useCallback(
    (e: React.KeyboardEvent) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        if (isDirectory) {
          onToggle();
        } else {
          (onOpen ?? onDoubleClick)?.();
        }
      } else if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) {
        e.preventDefault();
        const rect = (e.currentTarget as HTMLElement).getBoundingClientRect();
        onContextMenu({
          clientX: rect.left + rect.width / 2,
          clientY: rect.top + rect.height / 2,
          preventDefault: () => {},
          stopPropagation: () => {},
        } as unknown as React.MouseEvent);
      }
    },
    [isDirectory, onToggle, onOpen, onDoubleClick, onContextMenu],
  );

  const handleChevronClick = useCallback(
    (e: React.MouseEvent) => {
      e.stopPropagation();
      onToggle();
    },
    [onToggle],
  );

  /* ---- derived styles ---- */

  const paddingLeft = depth * INDENT_PX + 8; // 8 px base padding
  const fontWeight = depth === 0 ? 500 : 400;

  // Build the background colour — priority: selected or open > matched > default
  let backgroundColor: string | undefined;
  if (isSelected || isOpen) {
    // --color-sidebar-icon-active is the primary accent; 20 % opacity
    backgroundColor = 'color-mix(in srgb, var(--color-sidebar-icon-active) 20%, transparent)';
  } else if (isMatched) {
    backgroundColor = 'var(--color-explorer-search-highlight)';
  }

  // Git status drives text color; fall back to default
  const statusColor = gitStatusColor(node.gitStatus);
  // forceDim: caller explicitly requests the dimmed style (Brain Hub full-tree
  // browse showing infra files muted). Git status still wins — a modified .db
  // should show its status color, not be flattened to hidden-grey.
  const isHidden = !statusColor && (isHiddenNode(node.name) || !!forceDim);
  const textColor = statusColor
    ?? (isHidden ? 'var(--color-hidden-text)' : 'var(--color-text)');
  const badge = gitStatusBadge(node.gitStatus);
  const isSystemFile = depth === 0 && SYSTEM_NAMES.has(node.name);
  // System files: dimmed at rest but interactive (hover restores opacity via CSS class)
  const rowOpacity = isSystemFile ? 0.5 : (node.gitStatus === 'ignored' || isHidden) ? 0.7 : 1;

  // Icon color: git status > hidden dimming > file-type color
  const iconColor = statusColor
    ?? (isHidden
      ? 'var(--color-hidden-icon)'
      : (isDirectory
        ? (isExpanded ? 'var(--color-icon-folder-open)' : 'var(--color-icon-folder)')
        : undefined));

  /* ---- render ---- */

  return (
    <div
      data-testid="tree-row"
      data-open={isOpen || undefined}
      role="treeitem"
      aria-level={depth + 1}
      aria-expanded={isDirectory ? isExpanded : undefined}
      aria-selected={isSelected}
      tabIndex={tabStop ? 0 : -1}
      className={`tree-node-row text-small${isDragOver ? ' drag-over' : ''}`}
      draggable
      onDragStart={handleDragStart}
      onDragOver={isDirectory ? onDragOver : undefined}
      onDragLeave={isDirectory ? onDragLeave : undefined}
      onDrop={isDirectory ? onDrop : undefined}
      style={{
        ...style,
        paddingLeft,
        fontWeight,
        backgroundColor,
        color: textColor,
        opacity: rowOpacity,
        display: 'flex',
        alignItems: 'center',
        gap: '4px',
        paddingRight: '12px',
        cursor: 'pointer',
        userSelect: 'none',
        lineHeight: '32px',
        position: style.position,
        boxSizing: 'border-box',
      }}
      onClick={handleClick}
      onDoubleClick={handleDoubleClick}
      onContextMenu={handleContextMenu}
      onKeyDown={handleKeyDown}
    >
      {/* Indent guides — one vertical line per ancestor depth */}
      {Array.from({ length: depth }, (_, i) => (
        <span
          key={i}
          aria-hidden="true"
          style={{
            position: 'absolute',
            left: i * INDENT_PX + 8 + INDENT_PX / 2,
            top: 0,
            bottom: 0,
            width: '1px',
            backgroundColor: 'var(--color-explorer-indent-guide)',
            pointerEvents: 'none',
          }}
        />
      ))}

      {/* Expand / collapse chevron (directories only) */}
      {isDirectory ? (
        <span
          className="material-symbols-outlined icon-sm"
          data-testid="tree-chevron"
          onClick={handleChevronClick}
          aria-hidden="true"
          style={{
            width: '16px',
            flexShrink: 0,
            transition: CHEVRON_TRANSITION,
            transform: isExpanded ? 'rotate(90deg)' : 'rotate(0deg)',
            display: 'inline-flex',
            alignItems: 'center',
            justifyContent: 'center',
          }}
        >
          chevron_right
        </span>
      ) : (
        /* Spacer to keep files aligned with folder names */
        <span style={{ width: '16px', flexShrink: 0 }} aria-hidden="true" />
      )}

      {/* Node icon — with symlink overlay for linked directories */}
      {/* One slot width for files (type badge) and folders, so names line up. */}
      <span
        className="file-icon-slot"
        style={{ position: 'relative' }}
        aria-hidden="true"
        data-testid="tree-icon-slot"
      >
        {isDirectory ? (
          <span
            className="material-symbols-outlined icon-sm"
            style={{
              color: iconColor,
            }}
          >
            {isExpanded ? 'folder_open' : 'folder'}
          </span>
        ) : (
          <FileTypeIcon name={node.name} color={iconColor} />
        )}
        {node.isSymlink && (
          <span
            className="material-symbols-outlined icon-xs"
            title={t('ui.TreeNodeRow.linkedFolder')}
            style={{
              position: 'absolute',
              bottom: '-2px',
              right: '-4px',
              color: 'var(--color-text-muted)',
            }}
          >
            link
          </span>
        )}
      </span>

      {/* Node name — inline input when renaming */}
      {isRenaming ? (
        <InlineRenameInput
          name={node.name}
          onSubmit={onRenameSubmit}
          onCancel={onRenameCancel}
        />
      ) : (
        <span
          style={{
            flex: 1,
            overflow: 'hidden',
            textOverflow: 'ellipsis',
            whiteSpace: 'nowrap',
          }}
          title={node.name}
        >
          {node.name}
        </span>
      )}

      {/* Git status badge (A/M/D/U/R/C) — always visible when status is set */}
      {badge && (
        <span
          data-testid="git-status-badge"
          title={node.gitStatus}
          className="text-meta"
          style={{
            fontWeight: 600,
            lineHeight: '16px',
            padding: '0 4px',
            borderRadius: '3px',
            color: badge.color,
            backgroundColor: badge.bg,
            flexShrink: 0,
            letterSpacing: '0.02em',
            fontFamily: 'var(--font-family-mono)',
          }}
        >
          {badge.label}
        </span>
      )}

      {/* CRUD action icons — visible on hover only */}
      <span
          className="tree-node-actions"
          data-testid="crud-actions"
          aria-label={t('common.label.actions')}
          style={{
            display: 'none', /* shown via CSS :hover on parent */
            gap: '2px',
            flexShrink: 0,
            alignItems: 'center',
          }}
        >
          {isDirectory && (
            <span
              className="material-symbols-outlined icon-xs"
              style={{
                color: 'var(--color-explorer-accent)',
                cursor: 'pointer',
              }}
              title={t('ui.TreeNodeRow.newItem')}
            >
              add
            </span>
          )}
          <span
            className="material-symbols-outlined icon-xs"
            style={{
              color: 'var(--color-explorer-accent)',
              cursor: 'pointer',
            }}
            title={t('ui.TreeNodeRow.moreActions')}
          >
            more_horiz
          </span>
        </span>
    </div>
  );
});

export default TreeNodeRow;
