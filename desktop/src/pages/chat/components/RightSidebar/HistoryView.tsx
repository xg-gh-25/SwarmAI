/**
 * History mode view — a searchable, time-grouped list of all chat sessions.
 *
 * Two modes, selected by props:
 * - **Uncontrolled (legacy):** no `searchText`/`onSearchTextChange` → HistoryView
 *   owns its search state and filters the pre-grouped `groupedSessions` by TITLE
 *   (client-side substring). This is the original Radar-sidebar behavior.
 * - **Controlled (HistoryOverlay):** parent passes `searchText` +
 *   `onSearchTextChange` and (when a query is active) `searchResults` — a flat
 *   list from the backend CONTENT FTS endpoint. When `searchResults` is non-null
 *   it is rendered INSTEAD of the grouped fallback, so real message-content
 *   search results actually surface (the point of the History overlay). An empty
 *   query → `searchResults=null` → the time-grouped full list (fallback).
 *
 * Sessions are pre-grouped by the parent (Today/Yesterday/This Week/This
 * Month/Older). Clicking a session calls `onSelectSession`; the back arrow (when
 * not `hideHeader`) calls `onBack`.
 *
 * Key exports:
 * - `HistoryView` — the History mode component
 */

import { useEffect, useRef, useState, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import type { ChatSession } from '../../../../types';
import type { HistoryViewProps } from './types';
import { TIME_GROUP_LABEL_KEYS } from '../../constants';
import { type GroupedSessions } from '../../utils';
import { useShortTitles } from '../../shortTitle';

/** When a chat was last used: the time today, the day (and time) before that. */
function whenText(at: string): string {
  const d = new Date(at);
  if (Number.isNaN(d.getTime())) return '';
  const now = new Date();
  const pad = (n: number) => String(n).padStart(2, '0');
  const clock = `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  if (d.toDateString() === now.toDateString()) return clock;
  const day = `${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  return d.getFullYear() === now.getFullYear() ? `${day} ${clock}` : `${d.getFullYear()}-${day}`;
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function HistoryView({
  groupedSessions,
  agents,
  onSelectSession,
  onDeleteSession,
  onBack,
  searchText: controlledSearchText,
  onSearchTextChange,
  searchResults,
  isSearching = false,
  hideHeader = false,
  onPreview,
  selectedSessionId,
}: HistoryViewProps) {
  const { t } = useTranslation();
  // Row-click: preview-in-place (overlay) when onPreview is provided; else the
  // legacy select-and-go behavior. Kept as one handler so keyboard + click agree.
  const activateRow = onPreview ?? onSelectSession;

  // Controlled when the parent supplies BOTH the value and the change handler.
  const isControlled = controlledSearchText !== undefined && onSearchTextChange !== undefined;
  const [internalSearchText, setInternalSearchText] = useState('');
  const searchText = isControlled ? controlledSearchText! : internalSearchText;
  const setSearchText = (value: string) => {
    if (isControlled) onSearchTextChange!(value);
    else setInternalSearchText(value);
  };

  // -------------------------------------------------------------------------
  // Uncontrolled fallback: title-only client filter over groupedSessions.
  // (In controlled mode with injected searchResults we do NOT filter here —
  // the backend already matched by content.)
  // -------------------------------------------------------------------------

  const filteredGroups: GroupedSessions[] = useMemo(() => {
    const query = searchText.trim().toLowerCase();
    if (isControlled || !query) return groupedSessions;

    return groupedSessions
      .map((g) => ({
        group: g.group,
        sessions: g.sessions.filter((s) =>
          `${s.shortTitle ?? ''}\n${s.title}`.toLowerCase().includes(query),
        ),
      }))
      .filter((g) => g.sessions.length > 0);
  }, [groupedSessions, searchText, isControlled]);

  // Are we showing injected content-search results instead of the grouped list?
  // Show the results pane when we have results (incl. empty []) OR when a query
  // is active and its first fetch is still in flight — so the initial search
  // shows a "Searching…" hint instead of briefly flashing the grouped fallback.
  const queryActive = searchText.trim().length > 0;
  const showingResults = searchResults != null || (isControlled && queryActive && isSearching);

  // said only when there is more than one to tell apart
  const agentName = (agentId: string): string | null => (agents.length > 1
    ? agents.find((a) => a.id === agentId)?.name ?? 'Unknown' : null);

  // The chats on screen that have no short title yet are named (shortTitle.ts): the rows
  // seen, not the whole history.
  const rowsRef = useRef<HTMLDivElement>(null);
  const [seen, setSeen] = useState<string[]>([]);
  const named = useShortTitles(seen);
  const nameOf = (s: ChatSession): string | undefined => s.shortTitle ?? named[s.id];
  const listed = showingResults ? searchResults : filteredGroups;
  useEffect(() => {
    const box = rowsRef.current;
    if (!box || typeof IntersectionObserver === 'undefined') return undefined;
    const io = new IntersectionObserver((entries) => {
      const ids = entries.filter((e) => e.isIntersecting).map((e) => (e.target as HTMLElement).dataset.unnamed!);
      if (ids.length) setSeen((was) => [...new Set([...was, ...ids])]);
    }, { root: box });
    box.querySelectorAll('[data-unnamed]').forEach((el) => io.observe(el));
    return () => io.disconnect();
  }, [listed]);

  // -------------------------------------------------------------------------
  // A single session row (shared by grouped + flat-results rendering)
  // -------------------------------------------------------------------------

  const renderSessionRow = (session: ChatSession) => (
    <div
      key={session.id}
      data-unnamed={session.shortTitle || session.unattended ? undefined : session.id}
      className={`group relative flex items-center gap-2 px-3 py-2 rounded-xl
        transition-colors cursor-pointer
        ${session.id === selectedSessionId
          ? 'bg-[var(--color-hover)] text-[var(--color-text)]'
          : 'text-[var(--color-text-muted)] hover:bg-[var(--color-hover)] hover:text-[var(--color-text)]'}`}
      onClick={() => activateRow(session)}
      role="button"
      tabIndex={0}
      aria-selected={session.id === selectedSessionId}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          activateRow(session);
        }
      }}
    >
      <div className="flex-1 min-w-0" title={session.title}>
        <p className="flex items-baseline gap-2">
          <span className="min-w-0 flex-1 truncate text-body leading-5 font-medium text-[var(--color-text)]" data-testid="history-name">
            {nameOf(session) ?? session.title}
          </span>
          <span className="flex-none text-small tabular-nums opacity-80 group-hover:opacity-0">{whenText(session.lastAccessedAt)}</span>
        </p>
        {/* the first words under the name (nothing to add while they ARE the name) */}
        {(nameOf(session) || agentName(session.agentId)) && (
          <p className="truncate text-small leading-4 opacity-80">
            {[agentName(session.agentId), nameOf(session) ? session.title : null].filter(Boolean).join(' · ')}
          </p>
        )}
      </div>

      {/* Delete button — visible on hover */}
      <button
        onClick={(e) => {
          e.stopPropagation();
          onDeleteSession(session);
        }}
        aria-label={t('ui.HistoryView.deleteSession', { title: session.title })}
        className="absolute right-2 top-1.5 p-1 rounded opacity-0 group-hover:opacity-100 focus-visible:opacity-100
          hover:bg-[var(--color-border)]
          text-[var(--color-text-muted)] hover:text-[var(--color-text)]
          transition-opacity"
      >
        <span className="material-symbols-outlined icon-xs">delete</span>
      </button>
    </div>
  );

  const hasQuery = searchText.trim().length > 0;

  // -------------------------------------------------------------------------
  // Render
  // -------------------------------------------------------------------------

  return (
    <div className="flex flex-col h-full">
      {/* Header: back arrow + title (suppressed when host provides its own) */}
      {!hideHeader && (
        <div className="flex items-center gap-2 px-3 py-2 border-b border-[var(--color-border)]">
          <button
            onClick={onBack}
            className="p-1 rounded hover:bg-[var(--color-hover)] transition-colors"
            aria-label={t('ui.HistoryView.back')}
          >
            <span className="material-symbols-outlined icon-sm text-[var(--color-text-muted)]">
              arrow_back
            </span>
          </button>
          <span className="text-sm font-medium text-[var(--color-text)]">
            {t('chat.history')}
          </span>
        </div>
      )}

      {/* Search input */}
      <div className="px-3 py-2">
        <div className="relative">
          <span
            className="material-symbols-outlined icon-xs absolute left-2 top-1/2 -translate-y-1/2
              text-[var(--color-text-muted)]"
            aria-hidden="true"
          >
            search
          </span>
          <input
            type="text"
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            placeholder={isControlled ? t('ui.HistoryView.searchConversations') : t('ui.HistoryView.searchSessions')}
            className="w-full pl-7 pr-2 py-1.5 text-[12.5px] rounded
              bg-[var(--color-input-bg,var(--color-bg))]
              border border-[var(--color-border)]
              text-[var(--color-text)]
              placeholder:text-[var(--color-text-muted)]
              focus:outline-none focus:ring-1 focus:ring-primary"
          />
        </div>
      </div>

      {/* Result list */}
      <div ref={rowsRef} className="flex-1 overflow-y-auto px-2 pb-2 space-y-0.5">
        {showingResults ? (
          /* Controlled content-search results (flat list). `searchResults` is
             null while the first query is still in flight → treat as empty +
             isSearching so the "Searching…" hint shows. */
          (searchResults?.length ?? 0) === 0 ? (
            <p className="px-3 py-4 text-[11px] text-[var(--color-text-muted)] text-center">
              {isSearching ? t('ui.HistoryView.searching') : t('ui.HistoryView.noMatchingConversations')}
            </p>
          ) : (
            <>
              <p className="px-3 py-1.5 text-[11px] font-medium text-[var(--color-text-muted)] uppercase tracking-wider">
                {t('ui.HistoryView.resultCount', { count: searchResults!.length })}
              </p>
              {searchResults!.map(renderSessionRow)}
            </>
          )
        ) : filteredGroups.length === 0 ? (
          <p className="px-3 py-4 text-[11px] text-[var(--color-text-muted)] text-center">
            {hasQuery ? t('ui.HistoryView.noMatchingSessions') : t('chat.noHistory')}
          </p>
        ) : (
          filteredGroups.map((group, groupIndex) => (
            <div key={group.group}>
              {/* Time-period heading */}
              <p
                className={`px-3 py-1.5 text-[11px] font-medium text-[var(--color-text-muted)]
                  uppercase tracking-wider${groupIndex > 0 ? ' mt-2.5' : ''}`}
              >
                {t(TIME_GROUP_LABEL_KEYS[group.group])}
              </p>
              {group.sessions.map(renderSessionRow)}
            </div>
          ))
        )}
      </div>
    </div>
  );
}
