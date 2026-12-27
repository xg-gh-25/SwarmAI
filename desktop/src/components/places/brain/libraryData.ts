/**
 * libraryData — what LibraryView reads (GET /library/native, /recent, /mounts, /health,
 * /search), as served, and the texts of a size. Grouping and names: layout/libraryRecent.
 *
 * @exports NativeStore, RecentFeed, MountRow, MountsList, HealthReport, SearchHit, SearchResult, fmtBytes
 */
import type { RecentItem, RecentSource } from '../../layout/libraryRecent';

export interface NativeStore { category_count: number; categories: Array<{ name: string; file_count: number; total_bytes: number }> }
export interface RecentFeed {
  window_days: number; count: number; items: RecentItem[];
  this_week?: number; last_week?: number; by_source?: Partial<Record<RecentSource, number>>;
}
export interface MountRow {
  id: string; path: string; kind: 'code' | 'docs' | 'url';
  /** a UTC stamp without a zone, null until first read: its presence means a search reaches the folder */
  last_synced?: string | null;
  health: 'fresh' | 'stale' | 'missing'; enabled: boolean;
}
export interface MountsList { count: number; mounts: MountRow[] }
/** The weekly check's own record of what it archived (`at` in epoch seconds). */
export interface HealthReport { auto_archived?: { at: number; count: number } }
export interface SearchHit { domain: string; title: string; source: string; content?: string; mount_id?: string | null }
export interface SearchResult { query: string; count?: number; hits: SearchHit[]; error?: string }

export function fmtBytes(n: number): string {
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${Math.round(n / 1e6)} MB`;
  if (n >= 1e3) return `${Math.round(n / 1e3)} KB`;
  return `${n} B`;
}
