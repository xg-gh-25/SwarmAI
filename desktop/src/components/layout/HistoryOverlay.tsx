/**
 * HistoryOverlay — the left-nav "History" surface: a READ-ONLY browser.
 *
 * Opens on `swarm:show-history`. Two panes, and no message box: a chat goes on in its tab.
 *   • LEFT  — the searchable session list (HistoryView; content-FTS search box,
 *             empty query → time-grouped fallback). The person's own chats by
 *             default; what SwarmAI started by itself (Bots, automatic runs) is
 *             behind a switch above it.
 *   • RIGHT — a READ-ONLY preview of the selected session's messages.
 *
 * Clicking a list row PREVIEWS the session in-place — it does NOT occupy a chat
 * tab, switch agent, or touch the active (possibly streaming) tab. The preview
 * uses pure local state (never messageStoreRegistry — that's tabId-keyed).
 *
 * "Resume in tab" is the ONLY tab-occupying action. It delegates the landing
 * decision + execution to `onResume` (ChatPage), which focuses an already-open
 * tab / opens a new tab / reuses an idle tab / or — when all tabs are busy —
 * toasts and stays put. onResume returns whether it actually landed; the overlay
 * closes only when it did.
 *
 * @exports HistoryOverlay
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import { overlayQuery } from './overlayQueries';
import { Segmented } from '../overlay';
import { HistoryView } from '../../pages/chat/components/RightSidebar/HistoryView';
import { MessageBubble } from '../../pages/chat/components/MessageBubble';
import type { ChatSession, Message } from '../../types';
import { groupSessionsByTime, toDisplayMessage } from '../../pages/chat/utils';
import { searchService } from '../../services/search';
import { chatService } from '../../services/chat';

const DEBOUNCE_MS = 250;
/** Same page ChatPage loads for a tab (its INITIAL_TURNS): the last 20 user
 *  turns, each whole, sharing the turn-page ETag cache with a real tab load. */
const PREVIEW_TURNS = 20;

export interface HistoryContentProps {
  /** Agent scope for the session list (ChatPage's selectedAgentId, via bridge). */
  agentId: string | null;
  /** Delete a session (ChatPage's delete-confirm flow, via bridge). */
  onDeleteSession: (session: ChatSession) => void;
  /**
   * Resume the session in a chat tab. Returns `true` if it landed → overlay closes;
   * `false` (all tabs busy) → stays open. ChatPage's handleResumeSession, via bridge.
   */
  onResume: (session: ChatSession) => boolean;
  /** Close the surface (host's closeOverlay). */
  close: () => void;
}

/**
 * HistoryContent — the History browser surface (M3: migrated to OverlayHost registry).
 * Unlike the other surfaces it is DATA-REACTIVE + agent-scoped, so it self-fetches
 * `sessions`/`agents` from the shared TanStack Query cache (staying reactive to live
 * updates — a ref-bridge would go stale) and takes only the ChatPage-owned HANDLERS
 * (resume/delete) + the agent scope via the ctx bridge. Host owns the chrome + fresh
 * mount per open (so the former reset-on-close effect is gone).
 */
export function HistoryContent({ agentId, onDeleteSession, onResume, close }: HistoryContentProps) {
  const { t } = useTranslation();
  // Self-fetch, same query keys ChatPage uses → shares the cache, stays reactive.
  const { data: sessions = [] } = useQuery({ ...overlayQuery.historySessions(agentId), enabled: !!agentId });
  const { data: agents = [] } = useQuery(overlayQuery.agents());
  // Which list: the person's own chats, or the sessions SwarmAI started by itself.
  const [scope, setScope] = useState<'mine' | 'unattended'>('mine');
  const inScope = (s: ChatSession) => !!s.unattended === (scope === 'unattended');
  const groupedSessions = useMemo(() => groupSessionsByTime(sessions.filter((s) => !!s.unattended === (scope === 'unattended'))), [sessions, scope]);

  const [searchText, setSearchText] = useState('');
  const [searchResults, setSearchResults] = useState<ChatSession[] | null>(null);
  const [isSearching, setIsSearching] = useState(false);
  const requestSeq = useRef(0);

  // Preview pane state (pure local — never MessageStore).
  const [previewSession, setPreviewSession] = useState<ChatSession | null>(null);
  const [previewMessages, setPreviewMessages] = useState<Message[]>([]);
  const [previewLoading, setPreviewLoading] = useState(false);
  const previewSeq = useRef(0);

  // Debounced backend FTS. Empty query → clear results → grouped fallback.
  useEffect(() => {
    const q = searchText.trim();
    if (!q) {
      requestSeq.current++;
      setSearchResults(null);
      setIsSearching(false);
      return;
    }
    setIsSearching(true);
    const seq = ++requestSeq.current;
    const timer = setTimeout(async () => {
      try {
        const results = await searchService.searchSessions(q);
        if (seq === requestSeq.current) {
          setSearchResults(results);
          setIsSearching(false);
        }
      } catch {
        if (seq === requestSeq.current) {
          setSearchResults([]);
          setIsSearching(false);
        }
      }
    }, DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [searchText]);

  // A chat deleted while a search is shown leaves its results too: the list is read again
  // after a delete, the search is not.
  const listed = useRef(new Set<string>());
  useEffect(() => {
    const now = new Set(sessions.map((s) => s.id));
    const gone = [...listed.current].filter((id) => !now.has(id));
    listed.current = now;
    if (gone.length) setSearchResults((r) => r && r.filter((s) => !gone.includes(s.id)));
  }, [sessions]);

  // Load the preview pane's messages when the selected session changes.
  useEffect(() => {
    if (!previewSession) {
      setPreviewMessages([]);
      setPreviewLoading(false);
      return;
    }
    const seq = ++previewSeq.current;
    setPreviewLoading(true);
    (async () => {
      try {
        const { messages: msgs } = await chatService.getSessionMessagesPage(previewSession.id, PREVIEW_TURNS);
        if (seq === previewSeq.current) {
          setPreviewMessages(msgs.map(toDisplayMessage));
          setPreviewLoading(false);
        }
      } catch {
        if (seq === previewSeq.current) {
          setPreviewMessages([]);
          setPreviewLoading(false);
        }
      }
    })();
  }, [previewSession]);

  // (Former reset-on-close effect removed — the host mounts this fresh on each open
  //  and unmounts on close, so transient state starts empty every time.)

  // If the previewed session disappears (deleted while previewed), clear the
  // pane so it doesn't show stale content with a dead Resume button.
  useEffect(() => {
    if (!previewSession) return;
    const inGrouped = sessions.some((s) => s.id === previewSession.id);
    const inResults = searchResults?.some((s) => s.id === previewSession.id) ?? false;
    // When a search is active, existence is authoritative from results; else from the grouped list.
    const stillExists = searchResults != null ? inResults : inGrouped;
    if (!stillExists) {
      setPreviewSession(null);
      setPreviewMessages([]);
      previewSeq.current++;
    }
  }, [sessions, searchResults, previewSession]);

  // the switch counts what is listed: the matches of a search, else every session
  const counted = searchResults ?? sessions;
  const unattended = counted.filter((s) => s.unattended).length;

  const handleResume = () => {
    if (!previewSession) return;
    const landed = onResume(previewSession);
    if (landed) close(); // all-busy → executor toasts, stay open
  };

  return (
      <div className="flex-1 min-h-0 flex" data-testid="history-overlay">
        {/* LEFT — session list */}
        <div className="w-[clamp(300px,34%,460px)] shrink-0 flex flex-col min-h-0">
          {(scope === 'unattended' || unattended > 0 || sessions.some((s) => s.unattended)) && (
            <div className="px-3 pt-3">
              <Segmented value={scope} onChange={setScope} options={[
                { key: 'mine', testid: 'history-mine', label: t('ui.HistoryView.mine', { count: counted.length - unattended }) },
                { key: 'unattended', testid: 'history-unattended', label: t('ui.HistoryView.unattended', { count: unattended }) },
              ]} />
            </div>
          )}
          <HistoryView
            groupedSessions={groupedSessions}
            agents={agents}
            onSelectSession={() => { /* preview-mode: row-click uses onPreview */ }}
            onDeleteSession={onDeleteSession}
            onBack={close}
            hideHeader
            searchText={searchText}
            onSearchTextChange={setSearchText}
            searchResults={searchResults && searchResults.filter(inScope)}
            isSearching={isSearching}
            onPreview={setPreviewSession}
            selectedSessionId={previewSession?.id}
          />
        </div>

        {/* RIGHT — read-only preview. min-w floor so the pane can't collapse to
            0 on a narrow window (the list keeps at least 300px). */}
        <div className="history-sheet flex-1 flex flex-col min-h-0 min-w-[280px] overflow-hidden" data-testid="history-preview">
          {!previewSession ? (
            <div className="flex-1 flex items-center justify-center text-small text-[var(--color-text-muted)]">
              {t('ui.HistoryOverlay.selectToPreview')}
            </div>
          ) : (
            <>
              <div className="flex items-center gap-3 px-5 py-2.5">
                <div className="flex-1 min-w-0">
                  <p className="text-body truncate text-[var(--color-text)]">{previewSession.title}</p>
                  <p className="text-meta text-[var(--color-text-muted)]">{t('ui.HistoryOverlay.readOnlyPreview')}</p>
                </div>
                <button
                  onClick={handleResume}
                  disabled={previewLoading}
                  className="btn-md btn-primary shrink-0 disabled:opacity-50 disabled:cursor-not-allowed"
                >
                  {t('ui.HistoryOverlay.resumeInTab')}
                </button>
              </div>
              <div className="flex-1 overflow-y-auto px-5 py-3">
                {previewLoading ? (
                  <p className="text-meta text-[var(--color-text-muted)] text-center py-6">{t('ui.HistoryOverlay.loading')}</p>
                ) : previewMessages.length === 0 ? (
                  <p className="text-meta text-[var(--color-text-muted)] text-center py-6">{t('ui.HistoryOverlay.noMessages')}</p>
                ) : (
                  previewMessages.map((m) => <MessageBubble key={m.id} message={m} readOnly />)
                )}
              </div>
            </>
          )}
        </div>
      </div>
  );
}
