/**
 * Workspace service for file reads, folder management, and workspace tree browsing.
 *
 * Key exports:
 * - ``workspaceService``        — Agent-scoped file reading (content and metadata); also
 *                                  ``getTree()`` and ``refreshTree()`` for the workspace
 *                                  explorer tree (GET /api/workspace/tree) with ETag caching
 * - ``folderService``           — Folder and file create, rename, move, trash
 * - ``workspaceLocationsService`` — Workspace overlay locations: list, one location's summary / tree / expand
 * - ``WORKSPACE_READ_TIMEOUT_MS`` — the bound on every Workspace overlay read (above)
 *
 * Conversion helpers:
 * - ``treeNodeToCamelCase``       — snake_case tree node → camelCase (recursive)
 */
import api from './api';
import type { WorkspaceFileContent, TreeNode } from '../types';

/** The most a Workspace overlay read (locations, summary, tree, expand) may take.
 *  Idle they take 0.02-0.3 s; the slowest legitimate one is two capped git calls
 *  (5 s status + 5 s log, core/workspace_locations GIT_TIMEOUT_S) plus queueing on
 *  the backend's nav pool. Past this the read fails and the overlay shows Retry,
 *  instead of a skeleton that never ends. */
export const WORKSPACE_READ_TIMEOUT_MS = 15_000;

// Convert snake_case file content to camelCase
const fileContentToCamelCase = (data: Record<string, unknown>): WorkspaceFileContent => {
  return {
    content: data.content as string,
    encoding: data.encoding as 'utf-8' | 'base64',
    size: data.size as number,
    mimeType: data.mime_type as string,
    readonly: (data.readonly as boolean | undefined) ?? false,
    revision: (data.revision as string | undefined) ?? '',
  };
};

// ─────────────────────────────────────────────────────────────────────────────
// Workspace tree converters and ETag cache (Cadence 3)
// ─────────────────────────────────────────────────────────────────────────────

/** Module-level ETag cache for the workspace tree endpoint.
 *
 * Stores the last ETag received from `GET /api/workspace/tree` and the
 * corresponding tree data. On subsequent `getTree()` calls the cached ETag
 * is sent via `If-None-Match`; if the server returns 304 the cached data
 * is returned without re-parsing. `refreshTree()` bypasses the cache to
 * force a fresh response after CRUD mutations.
 */
let _treeETag: string | null = null;
let _cachedTree: TreeNode[] | null = null;

/** Convert a snake_case tree node from the backend to a camelCase TreeNode (recursive).
 *
 * Children are recursively converted so the entire tree is camelCase on the frontend.
 * All files are user-manageable — no system-managed restrictions.
 */
export function treeNodeToCamelCase(data: Record<string, unknown>): TreeNode {
  // children: array → recurse, null → null (truncated/lazy-loadable), absent → undefined (file)
  let children: TreeNode[] | null | undefined;
  if (Array.isArray(data.children)) {
    children = (data.children as Record<string, unknown>[]).map(treeNodeToCamelCase);
  } else if (data.children === null) {
    children = null; // depth-truncated: lazy-loadable on expand
  } else {
    children = undefined; // file node or not provided
  }

  return {
    name: data.name as string,
    path: data.path as string,
    type: data.type as 'file' | 'directory',
    children,
    gitStatus: (data.git_status ?? data.gitStatus) as TreeNode['gitStatus'],
    isSymlink: (data.is_symlink ?? data.isSymlink) as boolean | undefined,
    changedCount: (data.changed_count ?? data.changedCount) as number | undefined,
    hidden: data.hidden as boolean | undefined,
  };
}

// ─────────────────────────────────────────────────────────────────────────────
// Agent-scoped file operations (existing)
// ─────────────────────────────────────────────────────────────────────────────

export const workspaceService = {
  /** Fetch the workspace filesystem tree.
   *
   * Sends `If-None-Match` with the cached ETag when available. If the
   * server responds with 304 Not Modified, the previously cached tree is
   * returned immediately. Otherwise the fresh response is cached and
   * converted from snake_case to camelCase via `treeNodeToCamelCase`.
   *
   * @param depth - Maximum folder depth (1–5). Omit for server default.
   */
  async getTree(depth?: number, opts: { fresh?: boolean } = {}): Promise<TreeNode[]> {
    const q = [depth != null ? `depth=${depth}` : '', opts.fresh ? 'fresh=true' : ''].filter(Boolean);
    const params = q.length ? `?${q.join('&')}` : '';
    const headers: Record<string, string> = {};
    if (_treeETag) {
      headers['If-None-Match'] = _treeETag;
    }

    try {
      const response = await api.get<Record<string, unknown>[]>(
        `/workspace/tree${params}`,
        { headers, timeout: WORKSPACE_READ_TIMEOUT_MS }
      );

      // Cache the ETag from the response
      const etag = response.headers?.['etag'] as string | undefined;
      if (etag) {
        _treeETag = etag;
      }

      const tree = response.data.map(treeNodeToCamelCase);
      _cachedTree = tree;
      return tree;
    } catch (error: unknown) {
      // Axios wraps 304 as an error in some configurations; also handle
      // the case where the interceptor converts it to an ApiError.
      const axiosErr = error as { statusCode?: number; response?: { status?: number } };
      const status = axiosErr.statusCode ?? axiosErr.response?.status;
      if (status === 304 && _cachedTree) {
        return _cachedTree;
      }
      throw error;
    }
  },

  /** Update the service-layer cached tree without a server round-trip.
   *
   * Call after local mutations (e.g., expandDirectory injecting children into
   * the tree) to keep _cachedTree in sync with React state. This prevents
   * the ETag poll from reverting locally-expanded nodes on 304 responses.
   */
  setCachedTree(tree: TreeNode[]): void {
    _cachedTree = tree;
  },

  /** Force-fetch the workspace tree, bypassing the ETag cache.
   *
   * Call this after CRUD mutations (create/delete project, create/delete
   * file, rename, etc.) to ensure the explorer reflects the latest state.
   */
  async refreshTree(depth?: number): Promise<TreeNode[]> {
    _treeETag = null;
    _cachedTree = null;
    return this.getTree(depth, { fresh: true });
  },

  /**
   * Lazy-expand a single directory that was returned with children: null
   * (depth-truncated). Returns the children nodes for that directory.
   */
  async expandDirectory(path: string, depth: number = 2): Promise<TreeNode[]> {
    const response = await api.get<Record<string, unknown>[]>(
      `/workspace/tree/expand`,
      { params: { path, depth }, timeout: WORKSPACE_READ_TIMEOUT_MS }
    );
    return response.data.map(treeNodeToCamelCase);
  },

  /**
   * Read file content
   * @param agentId The agent ID
   * @param path Relative path to the file
   * @param basePath Optional custom base path (e.g., from "work in a folder" selection)
   */
  async readFile(agentId: string, path: string, basePath?: string): Promise<WorkspaceFileContent> {
    const params: Record<string, string> = { path };
    if (basePath) {
      params.base_path = basePath;
    }
    const response = await api.get<Record<string, unknown>>(`/workspace/${agentId}/read`, {
      params,
    });
    return fileContentToCamelCase(response.data);
  },

  /**
   * Lightweight metadata (size, mime, absolute path) WITHOUT reading content —
   * for the unsupported-file card's OS-level actions (open/reveal/copy). The
   * base_path-aware counterpart of readFile; never fetches a large binary.
   */
  async readFileMeta(
    agentId: string,
    path: string,
    basePath?: string,
  ): Promise<{ name: string; path: string; size: number; mimeType: string; absolutePath: string }> {
    const params: Record<string, string> = { path };
    if (basePath) {
      params.base_path = basePath;
    }
    const response = await api.get<Record<string, unknown>>(`/workspace/${agentId}/file-meta`, {
      params,
    });
    const d = response.data;
    return {
      name: d.name as string,
      path: d.path as string,
      size: (d.size as number) ?? 0,
      mimeType: (d.mime_type as string) ?? 'application/octet-stream',
      absolutePath: (d.absolute_path as string) ?? '',
    };
  },
};

// ─────────────────────────────────────────────────────────────────────────────
// Workspace locations (design workspace-working-location.md v5): SwarmWS and the
// declared local repos, each browsed on its own. Every call names ONE location.
// ─────────────────────────────────────────────────────────────────────────────

export interface WorkspaceLocation { key: string; label: string; kind: 'default' | 'repo'; path: string }
export interface WorkspaceSummary { changed: number; lastCommitAt?: number | null }

export const workspaceLocationsService = {
  async list(): Promise<WorkspaceLocation[]> {
    return (await api.get<WorkspaceLocation[]>('/workspace/locations', { timeout: WORKSPACE_READ_TIMEOUT_MS })).data;
  },
  async summary(key: string, fresh = false): Promise<WorkspaceSummary> {
    const { data } = await api.get<{ changed: number; last_commit_at?: number | null }>(
      '/workspace/summary', { params: { location: key, ...(fresh ? { fresh: true } : {}) }, timeout: WORKSPACE_READ_TIMEOUT_MS });
    return { changed: data.changed, lastCommitAt: data.last_commit_at ?? null };
  },
  /** A repo location's tree (first level by default). */
  async tree(key: string, depth = 1, fresh = false): Promise<TreeNode[]> {
    const { data } = await api.get<Record<string, unknown>[]>('/workspace/tree', {
      params: { location: key, depth, ...(fresh ? { fresh: true } : {}) },
      timeout: WORKSPACE_READ_TIMEOUT_MS,
    });
    return data.map(treeNodeToCamelCase);
  },
  async expand(key: string, path: string): Promise<TreeNode[]> {
    const { data } = await api.get<Record<string, unknown>[]>('/workspace/tree/expand', {
      params: { location: key, path, depth: 1 },
      timeout: WORKSPACE_READ_TIMEOUT_MS,
    });
    return data.map(treeNodeToCamelCase);
  },
};

// ─────────────────────────────────────────────────────────────────────────────
// Folder CRUD service (POST /api/workspace/folders, POST /api/workspace/upload, PUT /api/workspace/rename, POST /api/workspace/trash)
// ─────────────────────────────────────────────────────────────────────────────

export interface AddedFile { path: string; renamed: 'taken' | 'unfit' | null; cleaned: boolean }

export const folderService = {
  /** Create a folder at the given relative path within the workspace. */
  async createFolder(path: string): Promise<void> {
    await api.post('/workspace/folders', { path });
  },

  /** Rename or move an item within the workspace. */
  async renameItem(oldPath: string, newPath: string): Promise<void> {
    await api.put('/workspace/rename', { old_path: oldPath, new_path: newPath });
  },

  /** Create an empty file at the given relative path. Returns 409 if already exists. */
  async createFile(path: string): Promise<void> {
    await api.post('/workspace/file', { path });
  },

  /** Put a file from the person's computer into a folder. `renamed`: the name was taken, or has
   *  characters a file cannot have everywhere. `cleaned`: a knowledge document was stored without
   *  what looked like a secret or cannot be seen. No time limit: a large file takes what it takes.
   *  The name goes on its own: a form writes some characters of it in another way. */
  async addFile(folder: string, file: File): Promise<AddedFile> {
    const form = new FormData();
    form.append('file', file, file.name);
    const { data } = await api.post<AddedFile>('/workspace/upload', form, { params: { folder, name: file.name }, timeout: 0 });
    return data;
  },

  /** Move an item to a new parent directory within the workspace. */
  async moveItem(oldPath: string, newParentPath: string): Promise<void> {
    const name = oldPath.split('/').pop() ?? oldPath;
    const newPath = newParentPath ? `${newParentPath}/${name}` : name;
    await api.put('/workspace/rename', { old_path: oldPath, new_path: newPath });
  },

  /** Move item to Trash (recoverable on macOS). Errors if trashing fails (no fallback to permanent delete). */
  async trashItem(path: string): Promise<void> {
    await api.post('/workspace/trash', { path });
  },
};
