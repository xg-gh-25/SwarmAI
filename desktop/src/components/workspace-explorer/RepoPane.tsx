/**
 * RepoPane — one repo location of the Workspace overlay, browsed read-only
 * (design workspace-working-location.md v5 §2–§4).
 *
 * Shows the repo's LOCAL MAIN checkout: first level from
 * `overlayQuery.workspaceRepoTree(key)`, each folder's children fetched the first
 * time it is opened (`workspaceLocationsService.expand`). It reads nothing of any
 * other location, run or session. State (open folders, filter, show-hidden, scroll,
 * selection) lives in this pane, which stays mounted while the overlay is open, so
 * switching away and back restores it.
 *
 * Rows: chevron, folder icon or `FileTypeIcon`, name, then `N changed` (folder) or
 * the M / U / D mark (file); hovering a file swaps that for Copy path. A click opens a file
 * beside the page.
 * Keys: ↑ ↓ select (with a file open: open the one before or after), ← → collapse / expand,
 * ↵ open (folder: toggle), Shift+F10 or the menu key: the row's menu, as by right-click:
 * Open / Copy path. No write action exists here.
 *
 * Exports: `RepoPane`, `flattenRows` (pure, tested), `REPO_FOOT` (the footer text i18n key).
 */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import clsx from 'clsx';
import { useTranslation } from 'react-i18next';
import { overlayQuery } from '../layout/overlayQueries';
import { OverlayEmpty, OverlayError } from '../layout/OverlayState';
import { FileTypeIcon } from '../common/FileTypeIcon';
import { copyPathNow } from '../common/CopyPathButton';
import { workspaceLocationsService, type WorkspaceLocation } from '../../services/workspace';
import type { TreeNode, GitStatus } from '../../types';
import { clearOnEscape } from '../bots/kit';
import { usePageCanvas } from '../places/PageCanvas';
import { pageFiles } from '../places/pageFiles';
import { FileWalk } from './FileWalk';
import { resolvePath } from './openPath';
import { RowMenu } from './RowMenu';
import { LocationHeader, PaneFooter, TreeSkeleton3 } from './workspaceParts';

/** i18n key of the pane footer text ("local main · read-only"). */
export const REPO_FOOT = 'ui.RepoPane.footer';

const MARK: Partial<Record<GitStatus, [string, string]>> = {
  modified: ['M', 'var(--color-git-modified)'],
  added: ['A', 'var(--color-git-added)'],
  untracked: ['U', 'var(--color-git-untracked)'],
  deleted: ['D', 'var(--color-git-deleted)'],
  renamed: ['R', 'var(--color-git-renamed)'],
  conflicting: ['C', 'var(--color-git-conflicting)'],
};

export interface Row { node: TreeNode; depth: number; open: boolean; loading: boolean }

/** The visible rows: open folders expanded with their loaded children; hidden
 *  entries dropped unless shown; with a filter, only loaded names that match and
 *  their ancestors (opened so the match is visible). */
export function flattenRows(
  top: TreeNode[], kids: Map<string, TreeNode[]>, open: Set<string>, loading: Set<string>,
  showHidden: boolean, query: string,
): Row[] {
  const q = query.trim().toLowerCase();
  const childrenOf = (n: TreeNode) => kids.get(n.path) ?? (Array.isArray(n.children) ? n.children : []);
  const matches = (n: TreeNode): boolean =>
    n.name.toLowerCase().includes(q) || (n.type === 'directory' && childrenOf(n).some(matches));
  const out: Row[] = [];
  const walk = (nodes: TreeNode[], depth: number) => {
    for (const n of nodes) {
      if (n.hidden && !showHidden) continue;
      if (q && !matches(n)) continue;
      const isOpen = n.type === 'directory' && (open.has(n.path) || (!!q && childrenOf(n).some(matches)));
      out.push({ node: n, depth, open: isOpen, loading: loading.has(n.path) });
      if (isOpen) walk(childrenOf(n), depth + 1);
    }
  };
  walk(top, 0);
  return out;
}

export function RepoPane({ loc, active }: { loc: WorkspaceLocation; active: boolean }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const treeQ = useQuery(overlayQuery.workspaceRepoTree(loc.key));
  const [kids, setKids] = useState<Map<string, TreeNode[]>>(() => new Map());
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const [loading, setLoading] = useState<Set<string>>(() => new Set());
  const [showHidden, setShowHidden] = useState(false);
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState<string | null>(null);
  const [menu, setMenu] = useState<{ x: number; y: number; node: TreeNode } | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const [refreshFailed, setRefreshFailed] = useState(false);
  const scrollRef = useRef<HTMLDivElement>(null);
  const scrollTop = useRef(0);

  const abs = useCallback((rel: string) => `${loc.path}/${rel}`, [loc.path]);
  // what the file routes call this checkout: asked once, by one of its files; asked again with
  // the next file when there was no answer
  const { file, open: openBeside } = usePageCanvas();
  const own = `${loc.path}/`;
  const [root, setRoot] = useState(own);
  const asked = useRef<Promise<string> | null>(null);
  const rootBy = useCallback((rel: string): Promise<string> => {
    asked.current ??= resolvePath(abs(rel)).then((path) => {
      if (path === null) asked.current = null;
      const at = path?.endsWith(`/${rel}`) ? path.slice(0, -rel.length) : own;
      setRoot(at);
      return at;
    });
    return asked.current;
  }, [abs, own]);
  const openFile = useCallback(async (rel: string, how: 'switch' | 'show' = 'switch') => {
    const path = (await rootBy(rel)) + rel;
    if (how === 'show') pageFiles.open('outputs', { path }); else openBeside({ path });
  }, [rootBy, openBeside]);
  const isOpen = (rel: string) => !!file && (file.path === root + rel || file.path === abs(rel));

  const load = useCallback(async (path: string) => {
    setLoading((s) => new Set(s).add(path));
    try {
      const children = await workspaceLocationsService.expand(loc.key, path);
      setKids((m) => new Map(m).set(path, children));
    } catch {
      setOpen((s) => { const n = new Set(s); n.delete(path); return n; });
    } finally {
      setLoading((s) => { const n = new Set(s); n.delete(path); return n; });
    }
  }, [loc.key]);

  const toggle = useCallback((n: TreeNode) => {
    if (n.type !== 'directory') return;
    setOpen((s) => {
      const next = new Set(s);
      if (next.has(n.path)) next.delete(n.path); else next.add(n.path);
      return next;
    });
    if (!open.has(n.path) && !kids.has(n.path) && !Array.isArray(n.children) && !n.isSymlink) void load(n.path);
  }, [open, kids, load]);

  const refresh = useCallback(async () => {
    setRefreshing(true);
    setRefreshFailed(false);
    try {
      // the tree's fresh=true rescans; the summary then reads that same new scan
      const tree = await workspaceLocationsService.tree(loc.key, 1, true);
      const summary = await workspaceLocationsService.summary(loc.key);
      qc.setQueryData(overlayQuery.workspaceRepoTree(loc.key).queryKey, tree);
      qc.setQueryData(overlayQuery.workspaceSummary(loc.key).queryKey, summary);
      const reopen = [...open].filter((p) => kids.has(p));
      setKids(new Map());
      await Promise.all(reopen.map(load));
    } catch {
      setRefreshFailed(true);
    } finally {
      setRefreshing(false);
    }
  }, [loc.key, qc, open, kids, load]);

  const rows = useMemo(
    () => flattenRows(treeQ.data ?? [], kids, open, loading, showHidden, query),
    [treeQ.data, kids, open, loading, showHidden, query],
  );

  const files = useMemo(() => rows.flatMap((r) => (r.node.type === 'directory' ? [] : [root + r.node.path])), [rows, root]);

  // a file was open when this pane came: its row is known once the checkout's name is
  const first = treeQ.data?.find((n) => n.type === 'file')?.path;
  const path = file?.path;
  useEffect(() => {
    if (path && first && !path.startsWith(own)) void rootBy(first);
  }, [path, first, own, rootBy]);
  // the open file is the selected row, also when ↑ and ↓ walked to it: once for each file, when
  // it was opened or its place became known, never because a folder was unfolded
  const shown = useRef<string | undefined>(undefined);
  useEffect(() => {
    if (!active || shown.current === path) return;
    if (!path) { shown.current = undefined; return; }
    if (!treeQ.data || !path.startsWith(root)) return;
    shown.current = path;
    if (!files.includes(path)) return;
    const rel = path.slice(root.length);
    setSelected(rel);
    scrollRef.current?.querySelector(`[data-testid="${CSS.escape(`repo-row-${rel}`)}"]`)?.scrollIntoView?.({ block: 'nearest' });
  }, [active, path, files, root, treeQ.data]);

  // keep the scroll position across a switch away and back (a hidden pane may lose it)
  useLayoutEffect(() => {
    if (active && scrollRef.current) scrollRef.current.scrollTop = scrollTop.current;
  }, [active]);
  const tree = useRef<HTMLDivElement>(null);
  const closeMenu = useCallback((back: boolean) => { setMenu(null); if (back) tree.current?.focus(); }, []);

  const onKey = (e: React.KeyboardEvent) => {
    // a file of this pane is open: the page walks the files (FileWalk)
    if (!rows.length || ((e.key === 'ArrowDown' || e.key === 'ArrowUp') && file && files.includes(file.path))) return;
    const i = Math.max(0, rows.findIndex((r) => r.node.path === selected));
    const row = rows[i];
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const j = Math.min(rows.length - 1, Math.max(0, i + (e.key === 'ArrowDown' ? 1 : -1)));
      setSelected(rows[j].node.path);
      scrollRef.current?.querySelector(`[data-row-index="${j}"]`)?.scrollIntoView?.({ block: 'nearest' });
    } else if (e.key === 'ArrowRight' && row.node.type === 'directory' && !row.open) {
      e.preventDefault(); toggle(row.node);
    } else if (e.key === 'ArrowLeft' && row.open) {
      e.preventDefault(); toggle(row.node);
    } else if (e.key === 'ContextMenu' || (e.shiftKey && e.key === 'F10')) {
      e.preventDefault();
      const at = scrollRef.current?.querySelector(`[data-row-index="${i}"]`)?.getBoundingClientRect();
      setSelected(row.node.path);
      setMenu({ x: (at?.left ?? 0) + 40, y: at?.bottom ?? 0, node: row.node });
    } else if (e.key === 'Enter') {
      e.preventDefault();
      if (row.node.type === 'directory') toggle(row.node);
      else void openFile(row.node.path);
    }
  };

  const header = (
    <LocationHeader loc={loc} onRefresh={() => void refresh()} refreshing={refreshing} refreshFailed={refreshFailed} />
  );
  const toolbar = (
    <div className="ou-tools">
      <label className="ou-filter">
        <span className="material-symbols-outlined icon-sm" aria-hidden>search</span>
        <input type="search" value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={clearOnEscape(query, setQuery)}
          placeholder={t('ui.RepoPane.filterLoaded')} aria-label={t('ui.RepoPane.filterLabel', { label: loc.label })}
          data-workspace-filter="" data-testid="repo-filter" />
      </label>
      <button type="button" onClick={() => setShowHidden((v) => !v)} data-testid="repo-show-hidden"
        title={showHidden ? t('ui.RepoPane.hideHidden') : t('ui.RepoPane.showHidden')} aria-label={showHidden ? t('ui.RepoPane.hideHidden') : t('ui.RepoPane.showHidden')} aria-pressed={showHidden}
        className={clsx('icon-btn hover:bg-[var(--color-hover)]', showHidden ? 'text-[var(--color-primary)]' : 'text-[var(--color-text-muted)]')}>
        <span className="material-symbols-outlined icon-sm">{showHidden ? 'visibility' : 'visibility_off'}</span>
      </button>
      <button type="button" onClick={() => setOpen(new Set())} title={t('ui.RepoPane.collapseAll')} aria-label={t('ui.RepoPane.collapseAll')} data-testid="repo-collapse-all"
        className="icon-btn text-[var(--color-text-muted)] hover:bg-[var(--color-hover)]">
        <span className="material-symbols-outlined icon-sm">unfold_less</span>
      </button>
    </div>
  );

  let body;
  if (!treeQ.data && treeQ.isError) {
    body = <OverlayError message={t('ui.RepoPane.loadError', { label: loc.label })} onRetry={() => void treeQ.refetch()}
      testid="repo-load-error" retryTestid="repo-retry" />;
  } else if (!treeQ.data) {
    body = <TreeSkeleton3 />;
  } else if (rows.length === 0) {
    body = query
      ? <OverlayEmpty testid="repo-no-match">{t('ui.RepoPane.noMatch', { query })}</OverlayEmpty>
      : <OverlayEmpty testid="repo-empty">{t('ui.RepoPane.emptyFolder')}</OverlayEmpty>;
  } else {
    body = (
      <div ref={tree} role="tree" aria-label={loc.label} tabIndex={0} onKeyDown={onKey} className="py-1 outline-none">
        {rows.map((r, i) => {
          const n = r.node;
          const dir = n.type === 'directory';
          const mark = n.gitStatus ? MARK[n.gitStatus] : undefined;
          return (
            <div key={n.path} role="treeitem" aria-expanded={dir ? r.open : undefined} aria-selected={selected === n.path}
              data-row-index={i} data-testid={`repo-row-${n.path}`}
              // the second click of a double click would close the file again
              onClick={(e) => { setSelected(n.path); if (dir) toggle(n); else if (e.detail < 2) void openFile(n.path); }}
              data-open={isOpen(n.path) || undefined}
              onContextMenu={(e) => { e.preventDefault(); setSelected(n.path); setMenu({ x: e.clientX, y: e.clientY, node: n }); }}
              style={{ paddingLeft: 10 + r.depth * 16 }}
              className="ou-tree-row group">
              <span aria-hidden="true" className={clsx('material-symbols-outlined icon-xs w-3.5 text-[var(--color-text-dim)] transition-transform duration-[120ms] motion-reduce:transition-none',
                r.open && 'rotate-90', !dir && 'invisible')}>chevron_right</span>
              <span className="file-icon-slot">
                {dir
                  ? <span className="material-symbols-outlined icon-sm text-[var(--color-icon-folder)]">{n.isSymlink ? 'folder_special' : r.open ? 'folder_open' : 'folder'}</span>
                  : <FileTypeIcon name={n.name} />}
              </span>
              <span className={clsx('flex-1 truncate', n.hidden ? 'text-[var(--color-text-dim)]' : 'text-[var(--color-text)]')}>{n.name}</span>
              {r.loading && <span className="material-symbols-outlined icon-xs animate-spin motion-reduce:animate-none text-[var(--color-text-dim)]">progress_activity</span>}
              <span className={clsx('flex items-center', !dir && 'group-hover:hidden')}>
                {dir && n.changedCount ? <span className="text-meta tabular-nums text-[var(--color-text-muted)]" data-testid="repo-changed-count">{t('ui.RepoPane.changedCount', { count: n.changedCount })}</span> : null}
                {!dir && mark ? <span className="font-mono text-meta font-semibold w-3.5 text-center" style={{ color: mark[1] }}>{mark[0]}</span> : null}
              </span>
              {!dir && (
                <span className="hidden group-hover:flex items-center gap-1">
                  <button type="button" className="icon-btn text-[var(--color-text-muted)] hover:bg-[var(--color-hover)]" title={t('ui.RepoPane.copyPath')} aria-label={t('ui.RepoPane.copyPath')}
                    onClick={(e) => { e.stopPropagation(); void copyPathNow(abs(n.path)); }}>
                    <span className="material-symbols-outlined icon-sm">content_copy</span>
                  </button>
                </span>
              )}
            </div>
          );
        })}
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0 flex-col" data-testid={`repo-pane-${loc.key}`}>
      {header}
      {toolbar}
      <div ref={scrollRef} onScroll={(e) => { scrollTop.current = e.currentTarget.scrollTop; }}
        className="flex-1 min-h-0 overflow-auto">{body}</div>
      <PaneFooter left={t(REPO_FOOT)} updatedAt={treeQ.dataUpdatedAt || null} />
      {active && <FileWalk paths={files} />}
      {menu && (
        <RowMenu x={menu.x} y={menu.y} label={menu.node.name} onClose={closeMenu} items={[
          ...(menu.node.type === 'file' ? [{ key: 'open', label: t('ui.RepoPane.open'), onSelect: () => { void openFile(menu.node.path, 'show'); } }] : []),
          { key: 'copy', label: t('ui.RepoPane.copyPath'), onSelect: () => { void copyPathNow(abs(menu.node.path)); } },
        ]} />
      )}
    </div>
  );
}
