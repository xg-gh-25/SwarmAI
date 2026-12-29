/**
 * TreeNodeRow — one row of a file tree: the SwarmWS tree (VirtualizedTree) and the Library's
 * (layout/LibraryTree). It reads no context: what it shows and does comes by its props, its
 * place by `style`.
 *
 * - Indented by its depth (16 px each), with a line for each folder it is in; a folder has a
 *   chevron that turns.
 * - What git says: a changed file has the colour and the letter of its change, a folder that
 *   holds changes says so in words.
 * - Dot files, lock files and the like are quieter.
 * - With `hasMenu` a button at its end opens the menu that a right-click opens; it is seen while
 *   the row is pointed at or focused.
 *
 * @exports TreeNodeRow, InlineRenameInput, TreeNodeRowProps
 */

import React, { useCallback, useEffect, useRef } from 'react';
import { useTranslation } from 'react-i18next';
import type { TreeNode } from '../../types';
import type { FileTreeItem } from './FileTreeNode';
import { fileTypeBadge, gitStatusColor, gitStatusBadge } from '../../utils/fileUtils';
import { clientToCssScale, rectToCssScale } from '../../utils/layoutViewport';
import { FileTypeIcon } from '../common/FileTypeIcon';
import { Tag } from '../look';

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
  /** Its menu has a button of its own. */
  hasMenu?: boolean;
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
  hasMenu,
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
      name: node.name,
      type: node.type as 'file' | 'directory',
      path: node.path,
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
      if (e.target !== e.currentTarget) return;      // its menu button's own key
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
        const client = rectToCssScale() / clientToCssScale();      // the menu takes a pointer position
        onContextMenu({
          currentTarget: e.currentTarget,
          clientX: (rect.left + rect.width / 2) * client,
          clientY: (rect.top + rect.height / 2) * client,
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

  const paddingLeft = depth * INDENT_PX + 8;

  let backgroundColor: string | undefined;
  if (isSelected || isOpen) {
    backgroundColor = 'color-mix(in srgb, var(--color-text) 11%, transparent)';
  } else if (isMatched) {
    backgroundColor = 'var(--color-explorer-search-highlight)';
  }

  // a folder says in words that it holds changes; its name stays as it is
  const changed = isDirectory && !!node.gitStatus && node.gitStatus !== 'ignored';
  const statusColor = isDirectory && changed ? undefined : gitStatusColor(node.gitStatus);
  const badge = changed ? null : gitStatusBadge(node.gitStatus);
  const isHidden = !statusColor && (isHiddenNode(node.name) || !!forceDim);
  const textColor = statusColor ?? (isHidden ? 'var(--color-text-muted)' : 'var(--color-text)');
  const rowOpacity = node.gitStatus === 'ignored' || (forceDim && isHidden) ? 0.7 : 1;
  const iconColor = isDirectory ? 'var(--color-text-muted)' : statusColor ?? (isHidden ? 'var(--color-hidden-icon)' : undefined);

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
      className={`tree-node-row text-body${isDragOver ? ' drag-over' : ''}`}
      draggable
      onDragStart={handleDragStart}
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
      style={{
        ...style,
        paddingLeft,
        backgroundColor,
        color: textColor,
        opacity: rowOpacity,
        display: 'flex',
        alignItems: 'center',
        gap: '8px',
        paddingRight: '10px',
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
            color: 'var(--color-text-muted)',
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

      {changed && <Tag hue="soon" data-testid="tree-changed">{t('ui.TreeNodeRow.changed')}</Tag>}

      {hasMenu && !isRenaming && (
        <button type="button" className="icon-btn tree-node-menu" tabIndex={-1} title={t('ui.TreeNodeRow.moreActions')} aria-label={t('ui.TreeNodeRow.moreActions')}
          data-testid="tree-more" onClick={(e) => { e.stopPropagation(); onContextMenu(e); }} onDoubleClick={(e) => e.stopPropagation()}>
          <span className="material-symbols-outlined icon-sm" aria-hidden>more_horiz</span>
        </button>
      )}
    </div>
  );
});

export default TreeNodeRow;
