/**
 * Shared types for the surviving RightSidebar bits after SwarmRadar was removed
 * (2026-08-02). The Radar shell + its sections are gone; these types now back
 * drag-to-chat, the recent-artifact entry and the History overlay.
 *
 * Key exports:
 * - ``DropPayload``       — Union type for drag-to-chat data transfer payloads
 * - ``RadarArtifact``     — Git-derived recently modified file entry
 * - ``HistoryViewProps``  — Props for the History mode session browser
 */

import type { Agent, ChatSession } from '../../../../types';
import type { GroupedSessions } from '../../utils';

// ---------------------------------------------------------------------------
// Drag-to-Chat payload
// ---------------------------------------------------------------------------

/**
 * Typed union describing data transferred when a Radar item is dragged onto
 * ChatInput.  Discriminated on the ``type`` field.
 */
export type DropPayload =
  | { type: 'file'; path: string; name: string }
  | { type: 'radar-todo'; id: string; title: string; context?: string }
  | { type: 'radar-artifact'; path: string; title: string };

// ---------------------------------------------------------------------------
// Component prop interfaces
// ---------------------------------------------------------------------------

/** Props for the History mode session browser. */
export interface HistoryViewProps {
  groupedSessions: GroupedSessions[];
  agents: Agent[];
  onSelectSession: (session: ChatSession) => void;
  onDeleteSession: (session: ChatSession) => void;
  onBack: () => void;
  /**
   * Controlled search text. When BOTH `searchText` and `onSearchTextChange`
   * are provided, the search input is controlled by the parent (so the parent
   * can debounce + drive a backend FTS query). When omitted, HistoryView keeps
   * its own internal search state (legacy title-only client filter).
   */
  searchText?: string;
  onSearchTextChange?: (value: string) => void;
  /**
   * Injected search results (content FTS). When non-null, these sessions are
   * rendered as a flat "search results" list INSTEAD of the internally-filtered
   * groupedSessions. `null`/undefined → show the time-grouped fallback. An empty
   * array → render the "no matching sessions" empty state.
   */
  searchResults?: ChatSession[] | null;
  /** True while a backend search request is in flight (shows a hint). */
  isSearching?: boolean;
  /** Suppress the internal back-arrow header (the host Modal provides its own). */
  hideHeader?: boolean;
  /**
   * Row-click handler for the History overlay's read-only preview. When
   * provided, clicking a row calls this (to preview the session in-place)
   * INSTEAD of `onSelectSession`, and does NOT close the overlay. When absent,
   * row-click falls back to `onSelectSession` (legacy behavior).
   */
  onPreview?: (session: ChatSession) => void;
  /** The session id currently shown in the preview pane — highlights its row. */
  selectedSessionId?: string;
}
