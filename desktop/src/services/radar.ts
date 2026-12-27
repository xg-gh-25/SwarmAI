/**
 * Radar artifact API service layer.
 *
 * Provides read access to recently modified workspace artifacts for the Radar
 * sidebar's Artifacts section. (Todo operations live in services/todos.ts —
 * the single canonical Todo service.)
 *
 * Exports:
 * - radarService              — Object with the artifact fetch method
 * - artifactToCamelCase       — Converts backend snake_case artifact to RadarArtifact
 */

import api from './api';

/** The closed role set (mirrors backend product_registry.Role — Artifacts B′ Run 2).
 *  `Other` is dropped at write time so it never reaches the frontend, but keep it in
 *  the union so an unexpected value stays typed (defensive render fallback). */
export type ProductRole = 'Deliverables' | 'Knowledge' | 'Pipeline' | 'Activity' | 'Other';

/** One product from the workspace product registry (Artifacts B′ Run 2, AC1).
 *  The role-typed source the Artifacts overlay projects from — replaces the git-log
 *  RadarArtifact view so gitignored decks surface. ROLE is computed ONCE in the backend
 *  (product_registry.derive_role); the frontend renders it, NEVER re-derives (run_4de279ca).
 *  Backend ProductResponse already emits camelCase, so this is a typed passthrough — no
 *  snake→camel mapper (unlike artifactToCamelCase, which only maps modified_at). */
export interface Product {
  path: string;
  role: ProductRole;
  kind: string;
  gitignored: boolean;
  firstProduced: string;
  lastTouched: string;
  /** Run-3 AC8: human label — task name for Pipeline rows, basename otherwise.
   *  OPTIONAL by type (Gate-2 meta Finding 3): the current backend always emits it,
   *  but the overlay handles its absence defensively (`p.displayLabel || fallback`),
   *  so an old-backend / rolled-back response degrades gracefully. The type matches
   *  that runtime contract rather than lying about a hard requirement. */
  displayLabel?: string;
  /** run_2b7230be: user favorite. OPTIONAL by type (same defensive contract as
   *  displayLabel) — the backend always emits it now, but an old/rolled-back
   *  response is treated as `false` via `p.starred ?? false` at the render site. */
  starred?: boolean;
  /** what the document calls itself (backend core/file_title); absent or null: only its name */
  title?: string | null;
}

export const radarService = {

  /** The chat that made an output: the session whose messages name `key` (a file or folder
   *  name, or a Swarm Out run id) most; null when none names it enough. */
  async fetchOutputSession(key: string): Promise<string | null> {
    const r = await api.get<{ session_id: string | null }>(`/artifacts/session?${new URLSearchParams({ key })}`);
    return r.data.session_id;
  },

  /** Fetch the workspace PRODUCT registry, role-typed (Artifacts B′ Run 2, AC1).
   *  The overlay's source — includes gitignored decks the git-log view could not see.
   *  Backend already emits camelCase; response is a typed passthrough. */
  async fetchProducts(workspaceId: string): Promise<Product[]> {
    const params = new URLSearchParams();
    params.append('workspace_id', workspaceId);
    const response = await api.get(`/artifacts/products?${params.toString()}`);
    // HTTP-boundary contract: never trust the TS cast across the wire. A non-array body
    // (backend hiccup / rolled-back shape) must degrade to [] so the Promise<Product[]>
    // contract holds — otherwise the overlay's `data.filter` crashes on a non-iterable.
    return Array.isArray(response.data) ? (response.data as Product[]) : [];
  },

  /** run_2b7230be: toggle a product's `starred` favorite flag. PUT /artifacts/products/star
   *  flips ONLY the boolean on an existing product row (404 on unknown path — never creates).
   *  The overlay calls this on a per-row star click with an optimistic cache update. */
  async setStarred(workspaceId: string, path: string, starred: boolean): Promise<void> {
    const params = new URLSearchParams();
    params.append('workspace_id', workspaceId);
    await api.put(`/artifacts/products/star?${params.toString()}`, { path, starred });
  },
};
