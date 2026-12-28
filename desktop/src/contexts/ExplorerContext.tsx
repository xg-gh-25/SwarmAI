/* eslint-disable react-refresh/only-export-components */
/**
 * Explorer context for the SwarmWS Workspace Explorer.
 *
 * Provides shared state between the TopBar and the
 * WorkspaceExplorer (VirtualizedTree). State is split into three
 * sub-contexts for render performance:
 *
 * - ``TreeDataContext``   — treeData, isLoading, error, refreshTree
 * - ``SelectionContext``  — expandedPaths, selectedPath, matchedPaths,
 *                           highlightedPaths
 * - ``SearchContext``     — searchQuery, setSearchQuery
 *
 * Key exports:
 * - ``ExplorerProvider``      — Wraps components that need explorer state
 * - ``useTreeData``           — Hook for tree data (fetch-only changes)
 * - ``useSelection``          — Hook for expand/collapse, focus, selection
 * - ``useSearch``             — Hook for search query (keystroke changes)
 *
 * Fetching (design workspace-working-location.md v5 §4): the provider lives inside
 * the Workspace overlay's SwarmWS pane, so it fetches when that pane is first shown,
 * never at app start, and it does not poll. It refetches on the user's refresh and
 * after a write (``refreshTree``). The first fetch is ``SWARMWS_TREE_DEPTH`` deep
 * (Knowledge / Projects and their first level); deeper folders load on expand, and
 * an expanded folder whose children are not loaded yet (restored or auto-expanded)
 * loads by itself, at most ``MAX_AUTOLOAD`` at a time.
 * ``showHidden`` (off by default) shows SwarmWS's root dot folders other than the
 * System section's (``.context`` / ``.claude``).
 *
 * Session persistence:
 * - ``expandedPaths`` is persisted to sessionStorage under key
 *   ``swarmws-explorer-state``.
 * - On mount, state is restored from sessionStorage; read failures fall
 *   back silently to defaults.
 */
import {
  createContext,
  useContext,
  useState,
  useCallback,
  useEffect,
  useRef,
  useMemo,
  useDeferredValue,
  startTransition,
  type ReactNode,
} from 'react';
import { workspaceService } from '../services/workspace';
import type { TreeNode } from '../types';

// ─────────────────────────────────────────────────────────────────────────────
// Public interface
// ─────────────────────────────────────────────────────────────────────────────

/** Tree sibling sort order. 'default' preserves the built-in ordering
 *  (dirs-first + date-desc for Knowledge/Attachments). The explicit modes
 *  REPLACE that ordering when chosen (a user's explicit sort wins over the
 *  date-desc heuristic — Gate-1 R2). No mtime/size sort: TreeNode carries no
 *  timestamp field, so those would require a backend tree-API change. */
export type SortMode = 'default' | 'name-asc' | 'name-desc' | 'git-first';

/** Persisted to sessionStorage under key "swarmws-explorer-state". */
export interface ExplorerSessionState {
  expandedPaths: string[];
}

// ─────────────────────────────────────────────────────────────────────────────
// Session storage helpers
// ─────────────────────────────────────────────────────────────────────────────

const SESSION_STORAGE_KEY = 'swarmws-explorer-state';

/** Serialize explorer session state to sessionStorage. */
export function saveSessionState(state: ExplorerSessionState): void {
  try {
    sessionStorage.setItem(SESSION_STORAGE_KEY, JSON.stringify(state));
  } catch {
    // Silently ignore quota exceeded or disabled sessionStorage
  }
}

/** Deserialize explorer session state from sessionStorage.
 *  Returns null on any read failure (missing, invalid JSON, etc.). */
export function loadSessionState(): ExplorerSessionState | null {
  try {
    const raw = sessionStorage.getItem(SESSION_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    // Basic shape validation
    if (
      parsed &&
      Array.isArray(parsed.expandedPaths)
    ) {
      return parsed as ExplorerSessionState;
    }
    return null;
  } catch {
    // Silently fall back to defaults on read failure
    console.warn('ExplorerContext: failed to read session state, using defaults');
    return null;
  }
}

// ─────────────────────────────────────────────────────────────────────────────
// Sub-context 1: TreeDataContext
// ─────────────────────────────────────────────────────────────────────────────

/** First-fetch depth: SwarmWS's sections (Knowledge, Projects) show their children. */
export const SWARMWS_TREE_DEPTH = 2;
/** Most folders loaded by themselves after one fetch (restored / auto-expanded). */
export const MAX_AUTOLOAD = 20;
/** Root dot folders the System section shows; every other root dot entry is hidden. */
const SYSTEM_DOT = new Set(['.context', '.claude']);
export const isHiddenRootEntry = (n: TreeNode): boolean => n.name.startsWith('.') && !SYSTEM_DOT.has(n.name);

interface TreeDataContextValue {
  treeData: TreeNode[];
  isLoading: boolean;
  error: string | null;
  /** Read the tree again; `first`: the folder that changed, read before the other open ones. */
  refreshTree: (first?: string) => Promise<void>;
  /** Root dot folders (`.artifacts`, backups) are shown only when true. */
  showHidden: boolean;
  setShowHidden: (v: boolean) => void;
}

const TreeDataContext = createContext<TreeDataContextValue | undefined>(undefined);

// ─────────────────────────────────────────────────────────────────────────────
// Sub-context 2: SelectionContext
// ─────────────────────────────────────────────────────────────────────────────

interface SelectionContextValue {
  expandedPaths: Set<string>;
  toggleExpand: (path: string) => void;
  expandAll: () => void;
  collapseAll: () => void;
  selectedPath: string | null;
  setSelectedPath: (path: string | null) => void;
  sortMode: SortMode;
  setSortMode: (mode: SortMode) => void;
  matchedPaths: Set<string>;
  highlightedPaths: Set<string>;
}

const SelectionContext = createContext<SelectionContextValue | undefined>(undefined);

// ─────────────────────────────────────────────────────────────────────────────
// Sub-context 3: SearchContext
// ─────────────────────────────────────────────────────────────────────────────

interface SearchContextValue {
  searchQuery: string;
  setSearchQuery: (query: string) => void;
}

const SearchContext = createContext<SearchContextValue | undefined>(undefined);

// ─────────────────────────────────────────────────────────────────────────────
// Tree helpers
// ─────────────────────────────────────────────────────────────────────────────

/** Git statuses that count as a live change worth surfacing/floating.
 *  SINGLE SOURCE shared by computeChangedAncestors (default-expand) AND
 *  VirtualizedTree's git-first sort — so the two can never drift (a file that
 *  sorts to the top under git-first is the same file whose dir auto-expands on
 *  load). `conflicting` is included deliberately — a merge conflict is exactly
 *  what should be revealed first. `deleted`/`ignored` are excluded: a deleted
 *  file has nothing to reveal by expanding, and ignored is not "work". */
export const CHANGED_GIT_STATUSES = new Set<string>([
  'modified', 'added', 'untracked', 'conflicting', 'renamed',
]);

/** Cap on how many changed-file ancestor dirs default-expand-changed will open
 *  on first load. Above this, the tree would burst fully open on a big refactor;
 *  fall back to zone defaults. */
export const MAX_AUTO_EXPAND_CHANGED_DIRS = 25;

/** Collect the ancestor DIRECTORY paths of every git-changed file in the tree.
 *
 *  Used by default-expand-on-first-load: expanding these paths makes uncommitted
 *  changes visible without manual drilling. Returns directory paths only — never
 *  the changed file's own path (you expand its container, not the file).
 *
 *  Only changes within the fetched tree depth are seen; deeper ones show when the user
 *  expands into them, consistent with lazy loading.
 *
 *  Pure — no side effects. */
export function computeChangedAncestors(nodes: TreeNode[]): Set<string> {
  const ancestors = new Set<string>();
  const walk = (list: TreeNode[], ancestorPaths: string[]): void => {
    for (const node of list) {
      if (node.type === 'directory') {
        if (node.children) walk(node.children, [...ancestorPaths, node.path]);
      } else if (node.gitStatus && CHANGED_GIT_STATUSES.has(node.gitStatus)) {
        for (const ap of ancestorPaths) ancestors.add(ap);
      }
    }
  };
  walk(nodes, []);
  return ancestors;
}

/** Collect all directory paths in a tree (for expandAll). */
function collectAllDirectoryPaths(nodes: TreeNode[]): string[] {
  const paths: string[] = [];
  function walk(node: TreeNode) {
    if (node.type === 'directory') {
      paths.push(node.path);
      node.children?.forEach(walk);
    }
  }
  nodes.forEach(walk);
  return paths;
}

// ─────────────────────────────────────────────────────────────────────────────
// Poll-merge helper (exported for testing)
// ─────────────────────────────────────────────────────────────────────────────

/**
 * Merge lazy-expanded children from a previous tree into a fresh tree.
 *
 * The 30s ETag poll refetches the tree at the server's default depth. Any
 * directory that was lazily expanded past that depth (its children injected
 * client-side via ``injectChildren``) comes back in the fresh tree with
 * ``children: null`` (depth-truncated), while its path remains in
 * ``expandedPaths``. Without this merge, ``flattenChildren`` renders those
 * directories as expanded-but-EMPTY until the user collapses and re-expands.
 *
 * This walks the FRESH tree (never the previous one), so a directory that was
 * DELETED on disk is simply absent from ``newTree`` and never gets stale
 * children re-injected — deletions are honored, not masked. Recursion descends
 * into re-injected subtrees so nested expansions (e.g. ``Projects`` AND
 * ``Projects/AIDLC`` both expanded) are all restored, not just the top level.
 *
 * A node is only patched when the fresh node has ``children === null`` AND the
 * previous tree had a non-null children array for the same path — i.e. we only
 * restore what the poll truncated, never overwrite children the server did send.
 *
 * Re-injected children are as they were when they were read; ``refreshTree`` then reads
 * those folders again (``restoredFolders``).
 *
 * Pure function — no side effects. Returns a new tree; unaffected nodes are
 * referentially reused.
 */
export function mergeExpandedChildren(
  newTree: TreeNode[],
  prevTree: TreeNode[] | null,
  expandedPaths: Set<string>,
): TreeNode[] {
  if (!prevTree || expandedPaths.size === 0) return newTree;

  // Index the previous tree's directory nodes by path for O(1) lookup.
  const prevByPath = new Map<string, TreeNode>();
  const indexPrev = (nodes: TreeNode[]): void => {
    for (const n of nodes) {
      if (n.type === 'directory') {
        prevByPath.set(n.path, n);
        if (n.children) indexPrev(n.children);
      }
    }
  };
  indexPrev(prevTree);

  const walk = (nodes: TreeNode[]): TreeNode[] =>
    nodes.map((node) => {
      if (node.type !== 'directory') return node;

      // Case 1: fresh node was truncated (children === null) but the path is
      // expanded and we have prior children → restore them, then recurse into
      // the restored subtree so nested expansions are also honored.
      if (node.children === null && expandedPaths.has(node.path)) {
        const prev = prevByPath.get(node.path);
        if (prev && prev.children) {
          return { ...node, children: walk(prev.children) };
        }
        return node;
      }

      // Case 2: fresh node has its own children → recurse (a descendant may be
      // truncated even when this level was sent).
      if (node.children) {
        return { ...node, children: walk(node.children) };
      }

      return node;
    });

  return walk(newTree);
}

/** *tree* with *children* as the rows of the folder at *targetPath*; the same rows when it is not there. */
function injectChildren(tree: TreeNode[], targetPath: string, children: TreeNode[]): TreeNode[] {
  return tree.map((node) => {
    if (node.path === targetPath) return { ...node, children };
    if (node.children && targetPath.startsWith(`${node.path}/`)) return { ...node, children: injectChildren(node.children, targetPath, children) };
    return node;
  });
}

/** The open folders whose rows a refresh took from before (`mergeExpandedChildren`), because the
 *  fresh tree is not that deep, outer ones first: what `refreshTree` reads again. One read gives
 *  a folder's rows and those of the folders in it, so a folder in one of these is left out. */
export function restoredFolders(fresh: TreeNode[], merged: TreeNode[], expandedPaths: Set<string>): string[] {
  const sent = new Set<string>();
  const index = (nodes: TreeNode[]) => nodes.forEach((n) => { if (n.children) { sent.add(n.path); index(n.children); } });
  index(fresh);
  const out: string[] = [];
  const read = new Set<string>();
  const walk = (nodes: TreeNode[]) => nodes.forEach((n) => {
    if (!n.children) return;
    if (!sent.has(n.path) && expandedPaths.has(n.path) && !read.has(n.path.slice(0, n.path.lastIndexOf('/')))) { out.push(n.path); read.add(n.path); }
    walk(n.children);
  });
  walk(merged);
  return out;
}

// ─────────────────────────────────────────────────────────────────────────────
// Search helpers (exported for property testing)
// ─────────────────────────────────────────────────────────────────────────────

/** Check if a node name matches the query (case-insensitive substring). */
export function substringMatch(name: string, query: string): boolean {
  if (!query) return false;
  return name.toLowerCase().includes(query.toLowerCase());
}

/** Find all matching paths and their ancestors in the tree.
 *
 *  Returns two sets:
 *  - ``matched`` — paths whose node name contains the query as a substring
 *  - ``ancestors`` — paths of all ancestor directories of matched nodes
 */
export function findMatches(
  nodes: TreeNode[],
  query: string,
): { matched: Set<string>; ancestors: Set<string> } {
  const matched = new Set<string>();
  const ancestors = new Set<string>();

  function walk(node: TreeNode, ancestorPaths: string[]): boolean {
    const isMatch = substringMatch(node.name, query);
    let hasMatchingDescendant = false;

    if (node.children) {
      for (const child of node.children) {
        if (walk(child, [...ancestorPaths, node.path])) {
          hasMatchingDescendant = true;
        }
      }
    }

    if (isMatch) {
      matched.add(node.path);
      for (const ap of ancestorPaths) ancestors.add(ap);
    }

    if (hasMatchingDescendant) {
      ancestors.add(node.path);
    }

    return isMatch || hasMatchingDescendant;
  }

  for (const node of nodes) walk(node, []);
  return { matched, ancestors };
}

// ─────────────────────────────────────────────────────────────────────────────
// Provider
// ─────────────────────────────────────────────────────────────────────────────

interface ExplorerProviderProps {
  children: ReactNode;
}

export function ExplorerProvider({ children }: ExplorerProviderProps) {
  // ── Restore session state on mount ──────────────────────────────────────
  const sessionState = useRef(loadSessionState());

  // ── Tree data state ────────────────────────────────────────────────────
  const [treeData, setTreeData] = useState<TreeNode[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  // ── Selection / expand state ───────────────────────────────────────────
  const [expandedPaths, setExpandedPaths] = useState<Set<string>>(
    () => new Set(sessionState.current?.expandedPaths ?? [])
  );
  const [selectedPath, setSelectedPath] = useState<string | null>(null);

  // ── Sort state (session-ephemeral — resets to default per session) ───────
  const [sortMode, setSortMode] = useState<SortMode>('default');

  // ── Search state ────────────────────────────────────────────────────────
  const [searchQuery, setSearchQuery] = useState('');
  // Deferred copy of the query: React lets this lag behind during rapid typing so
  // the expensive full-tree findMatches walk runs once when typing settles, not
  // once per keystroke. Snapshot/restore logic still keys off the immediate query.
  const deferredQuery = useDeferredValue(searchQuery);
  const [matchedPaths, setMatchedPaths] = useState<Set<string>>(() => new Set());
  const [highlightedPaths, setHighlightedPaths] = useState<Set<string>>(() => new Set());

  /** Snapshot of expandedPaths taken before the first search keystroke.
   *  Restored when the search query is cleared. */
  const preSearchExpandedPaths = useRef<Set<string> | null>(null);

  // ── Polling ref (declared early so fetchTree/refreshTree can seed it) ──
  const lastTreeRef = useRef<TreeNode[] | null>(null);

  // Latest expandedPaths, mirrored into a ref so the 30s poll effect (which has
  // an empty dep array and would otherwise capture the mount-time empty Set) can
  // read the current expansion state when merging lazy-loaded children.
  const expandedPathsRef = useRef<Set<string>>(expandedPaths);

  // Latest treeData, mirrored into a ref so toggleExpand can read the current
  // tree WITHOUT closing over treeData. Closing over it made toggleExpand a new
  // function on every 200 poll (treeData gets a fresh array reference), which
  // churned SelectionContext identity → a full re-render of every visible tree
  // row every 30s. Reading via the ref keeps toggleExpand referentially stable
  // (no deps) while still finding nodes in the latest tree.
  const treeDataRef = useRef<TreeNode[]>(treeData);

  // ── Fetch tree data on mount ───────────────────────────────────────────
  const fetchTree = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const tree = await workspaceService.getTree(SWARMWS_TREE_DEPTH);
      lastTreeRef.current = tree;
      setTreeData(tree);
    } catch (err: unknown) {
      const message =
        err instanceof Error ? err.message : 'Failed to load workspace tree';
      setError(message);
    } finally {
      setIsLoading(false);
    }
  // lastTreeRef is a stable ref — safe to omit from deps
   
  }, []);

  /** Which refresh is the last: an earlier one that is still reading must not put its older
   *  rows over what the later one read. */
  const refreshes = useRef(0);
  const refreshTree = useCallback(async (first?: string) => {
    const mine = ++refreshes.current;
    const over = () => mine !== refreshes.current;
    setError(null);
    try {
      const fresh = await workspaceService.refreshTree(SWARMWS_TREE_DEPTH);
      if (over()) return;
      // keep the folders the user had loaded (absent ones stay gone: the walk is on
      // the fresh tree)
      const tree = mergeExpandedChildren(fresh, lastTreeRef.current, expandedPathsRef.current);
      lastTreeRef.current = tree;
      workspaceService.setCachedTree(tree);
      setTreeData(tree);
      // what the walk does not reach is as it was before: read those open folders again, or a
      // file just made in one would not show. Two at a time (a read is a git status and a walk,
      // and every page of the app reads through the same two threads), the one asked for first.
      // One that cannot be read keeps what it had
      const todo = restoredFolders(fresh, tree, expandedPathsRef.current);
      const holds = (p: string) => !!first && (p === first || first.startsWith(`${p}/`));
      todo.sort((a, b) => Number(holds(b)) - Number(holds(a)));
      const next = async (): Promise<void> => {
        const path = todo.shift();
        if (!path || over()) return;
        const children = await workspaceService.expandDirectory(path).catch(() => null);
        if (children && !over()) {
          setTreeData((now) => {
            const updated = injectChildren(now, path, mergeExpandedChildren(children, now, expandedPathsRef.current));
            lastTreeRef.current = updated;
            workspaceService.setCachedTree(updated);
            return updated;
          });
        }
        await next();
      };
      await Promise.all([next(), next()]);
    } catch (err: unknown) {
      if (over()) return;
      const message =
        err instanceof Error ? err.message : 'Failed to load workspace tree';
      setError(message);
    }
  }, []);

  useEffect(() => {
    fetchTree();
  }, [fetchTree]);

  // No polling (design workspace-working-location.md v5 §4): the tree is fetched
  // when the SwarmWS pane opens, on refresh, and after a write.

  // ── Default-expand zone folders on first load (no saved session) ───────
  useEffect(() => {
    if (treeData.length === 0) return;
    // Only seed defaults when there's no saved session (expandedPaths is empty)
    if (expandedPaths.size > 0) return;
    // Only Knowledge expanded by default; Projects and Attachments start collapsed
    const defaultExpanded = ['Knowledge'];
    const defaults = treeData
      .filter((n) => n.type === 'directory' && defaultExpanded.includes(n.name))
      .map((n) => n.path);
    // Also expand the ancestors of any git-changed file so uncommitted work is
    // visible on first load without manual drilling (default-expand-changed).
    // Seeded into the SAME initial setExpandedPaths as the Knowledge default.
    // The search snapshot (separate effect below) captures whatever expandedPaths
    // holds at the first keystroke — and a keystroke cannot precede treeData load
    // (the input renders under the tree), so this seed always commits before any
    // snapshot. No snapshot/restore race in practice (Gate-1 R4).
    // Cap the auto-expand: on a big mid-refactor workspace (dozens of changed
    // dirs) expanding every changed ancestor would burst the tree fully open on
    // first load (meta-review MED). Above the cap, fall back to zone defaults
    // only; the user can drill in. Below it, auto-expand for the convenience it's meant to provide.
    const changedAncestors = computeChangedAncestors(treeData);
    const seed = changedAncestors.size <= MAX_AUTO_EXPAND_CHANGED_DIRS
      ? new Set<string>([...defaults, ...changedAncestors])
      : new Set<string>(defaults);
    if (seed.size > 0) {
      setExpandedPaths(seed);
    }
  // Only run once when treeData first populates
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [treeData]);

  // ── Persist session state on change ────────────────────────────────────
  useEffect(() => {
    // Mirror into the ref so the empty-dep poll effect sees the latest set.
    expandedPathsRef.current = expandedPaths;
    saveSessionState({
      expandedPaths: Array.from(expandedPaths),
    });
  }, [expandedPaths]);

  // ── Search: compute matchedPaths & highlightedPaths on query change ────
  useEffect(() => {
    if (!searchQuery) {
      // Query cleared — restore pre-search snapshot if we have one
      if (preSearchExpandedPaths.current !== null) {
        setExpandedPaths(preSearchExpandedPaths.current);
        preSearchExpandedPaths.current = null;
      }
      setMatchedPaths(new Set());
      setHighlightedPaths(new Set());
      return;
    }

    // Snapshot expandedPaths before the first search keystroke (immediate — keyed
    // on searchQuery, not the deferred value, so the snapshot is taken the instant
    // the user starts typing).
    if (preSearchExpandedPaths.current === null) {
      preSearchExpandedPaths.current = new Set(expandedPaths);
    }

    // Defer the expensive full-tree walk: while the user is typing rapidly,
    // deferredQuery lags behind searchQuery, so they are unequal and we skip the
    // walk entirely — findMatches runs ONCE when typing settles (deferred catches
    // up), instead of once per keystroke. Also avoids a clobber-on-clear race:
    // when searchQuery becomes '', the empty-branch above returns before this walk.
    if (deferredQuery !== searchQuery) return;

    // Use startTransition to avoid blocking UI during large-tree traversals
    startTransition(() => {
      const { matched, ancestors } = findMatches(treeData, deferredQuery);
      setMatchedPaths(matched);

      if (matched.size === 0) {
        // No matches — keep current expandedPaths, no auto-expand changes
        setHighlightedPaths(new Set());
        return;
      }

      // highlightedPaths = matchedPaths ∪ ancestors
      const highlighted = new Set(matched);
      for (const a of ancestors) highlighted.add(a);
      setHighlightedPaths(highlighted);

      // Temporarily override expandedPaths with highlightedPaths
      setExpandedPaths(highlighted);
    });
  // expandedPaths is intentionally omitted — we only snapshot it on the first
  // search keystroke via preSearchExpandedPaths ref, not on every expand/collapse.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchQuery, deferredQuery, treeData]);

  // ── Expand / collapse actions ──────────────────────────────────────────

  /** Set of paths currently being lazy-loaded (prevents duplicate fetches). */
  const loadingPaths = useRef<Set<string>>(new Set());

  // Keep the treeData ref current on every render so toggleExpand (which reads
  // the ref, not a closure) always sees the latest tree without being recreated.
  treeDataRef.current = treeData;

  const toggleExpand = useCallback((path: string) => {
    setExpandedPaths((prev) => {
      const next = new Set(prev);
      if (next.has(path)) {
        next.delete(path);
      } else {
        next.add(path);
      }
      return next;
    });

    // Lazy load: if the directory has children === null (depth-truncated),
    // fetch its children from the server and inject into the tree.
    const findNode = (nodes: TreeNode[], target: string): TreeNode | null => {
      for (const n of nodes) {
        if (n.path === target) return n;
        if (n.children && target.startsWith(n.path + '/')) {
          const found = findNode(n.children, target);
          if (found) return found;
        }
      }
      return null;
    };

    const node = findNode(treeDataRef.current, path);
    if (node && node.type === 'directory' && node.children === null && !loadingPaths.current.has(path)) {
      loadingPaths.current.add(path);
      workspaceService.expandDirectory(path).then((children) => {
        setTreeData((prev) => {
          const updated = injectChildren(prev, path, children);
          lastTreeRef.current = updated;
          // Keep service cache in sync so ETag poll (304) doesn't revert
          // expanded children. Without this, poll returns stale _cachedTree
          // which lacks the injected children → silent regression every 30s.
          workspaceService.setCachedTree(updated);
          return updated;
        });
      }).catch(() => {
        // Silently fail — node stays collapsed without children
      }).finally(() => {
        loadingPaths.current.delete(path);
      });
    }
  }, []);

  // An expanded folder whose children are not loaded (restored from the session, or
  // auto-expanded because it holds a change) loads by itself — bounded per pass.
  useEffect(() => {
    if (treeData.length === 0 || expandedPaths.size === 0) return;
    const pending: string[] = [];
    const walk = (nodes: TreeNode[]) => {
      for (const n of nodes) {
        if (pending.length >= MAX_AUTOLOAD) return;
        if (n.type !== 'directory' || !expandedPaths.has(n.path)) continue;
        if (n.children === null) {
          if (!loadingPaths.current.has(n.path)) pending.push(n.path);
        } else if (n.children) {
          walk(n.children);
        }
      }
    };
    walk(treeData);
    for (const path of pending) {
      loadingPaths.current.add(path);
      workspaceService.expandDirectory(path).then((children) => {
        setTreeData((prev) => {
          const updated = injectChildren(prev, path, children);
          lastTreeRef.current = updated;
          workspaceService.setCachedTree(updated);
          return updated;
        });
      }).catch(() => { /* stays collapsed-empty; a manual toggle retries */ })
        .finally(() => { loadingPaths.current.delete(path); });
    }
  }, [treeData, expandedPaths]);

  const expandAll = useCallback(() => {
    const allPaths = collectAllDirectoryPaths(treeData);
    setExpandedPaths(new Set(allPaths));
  }, [treeData]);

  const collapseAll = useCallback(() => {
    setExpandedPaths(new Set());
  }, []);

  // ── Memoized sub-context values ────────────────────────────────────────
  const [showHidden, setShowHidden] = useState(false);
  const shownTree = useMemo(
    () => (showHidden ? treeData : treeData.filter((n) => !isHiddenRootEntry(n))),
    [treeData, showHidden],
  );
  const treeDataValue = useMemo<TreeDataContextValue>(
    () => ({ treeData: shownTree, isLoading, error, refreshTree, showHidden, setShowHidden }),
    [shownTree, isLoading, error, refreshTree, showHidden]
  );

  const selectionValue = useMemo<SelectionContextValue>(
    () => ({
      expandedPaths,
      toggleExpand,
      expandAll,
      collapseAll,
      selectedPath,
      setSelectedPath,
      sortMode,
      setSortMode,
      matchedPaths,
      highlightedPaths,
    }),
    [
      expandedPaths,
      toggleExpand,
      expandAll,
      collapseAll,
      selectedPath,
      sortMode,
      matchedPaths,
      highlightedPaths,
    ]
  );

  const searchValue = useMemo<SearchContextValue>(
    () => ({ searchQuery, setSearchQuery }),
    [searchQuery]
  );

  // ── Render nested providers ────────────────────────────────────────────
  return (
    <TreeDataContext.Provider value={treeDataValue}>
      <SelectionContext.Provider value={selectionValue}>
        <SearchContext.Provider value={searchValue}>
          {children}
        </SearchContext.Provider>
      </SelectionContext.Provider>
    </TreeDataContext.Provider>
  );
}

// ─────────────────────────────────────────────────────────────────────────────
// Individual hooks (for performance-sensitive components)
// ─────────────────────────────────────────────────────────────────────────────

/** Subscribe to tree data only (changes on fetch). */
export function useTreeData(): TreeDataContextValue {
  const ctx = useContext(TreeDataContext);
  if (!ctx) throw new Error('useTreeData must be used within an ExplorerProvider');
  return ctx;
}

/** Subscribe to selection / expand / focus state (changes on user interaction). */
export function useSelection(): SelectionContextValue {
  const ctx = useContext(SelectionContext);
  if (!ctx) throw new Error('useSelection must be used within an ExplorerProvider');
  return ctx;
}

/** Subscribe to search query only (changes on every debounced keystroke). */
export function useSearch(): SearchContextValue {
  const ctx = useContext(SearchContext);
  if (!ctx) throw new Error('useSearch must be used within an ExplorerProvider');
  return ctx;
}
