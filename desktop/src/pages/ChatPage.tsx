/* eslint-disable react-refresh/only-export-components, react-hooks/exhaustive-deps */
/**
 * Main chat page component for SwarmAI.
 *
 * Renders the chat interface including message history, streaming indicators,
 * input area, TSCC panel, and right sidebars (Radar, History, File Browser).
 *
 * Streaming lifecycle state (messages, sessionId, pendingQuestion, isStreaming,
 * refs, and handler factories) is delegated to ``useChatStreamingLifecycle``.
 * This component focuses on:
 *
 * - JSX rendering and layout
 * - User interaction handlers (send, stop, answer, permission)
 * - Query hooks (agents, sessions, skills)
 * - Tab management
 *
 * @module ChatPage
 */
import { useState, useRef, useEffect, useLayoutEffect, useCallback, useMemo, useSyncExternalStore, lazy, Suspense } from 'react';
import { createPortal } from 'react-dom';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import type { Message, ContentBlock, Agent, ChatSession, UnifiedAttachment } from '../types';
import api from '../services/api';
import { newClientId } from '../services/clientId';
import { forgetCanvasComments, tabHasComments, tabList } from '../services/canvasComments';
import { chatService } from '../services/chat';
import { messageStoreRegistry } from '../stores/MessageStore';
import { agentsService } from '../services/agents';
import { skillsService } from '../services/skills';
import { workspaceService } from '../services/workspace';
import { Spinner, ConfirmDialog, ErrorBoundary, CredentialBanner } from '../components/common';
import { useSystemToasts } from '../hooks/useSystemToasts';
import { useHealth } from '../contexts/HealthContext';
import { deriveBackendLiveness } from '../hooks/useHealthMonitor';
import { useSessionMeta } from '../contexts/LayoutContext';
import { BACK_TO_CHAT_EVENT } from '../components/layout/useExclusiveOverlay';
import { useOverlay } from '../contexts/OverlayContext';
import type { UiContextSnapshot } from '../utils/uiContext';
import { ChatDropZone } from '../components/chat/ChatDropZone';
import { FilePreviewModal } from '../components/workspace/FilePreviewModal';
import FileViewerPanel from '../components/file-viewer/FileViewerPanel';
import { CanvasShown } from '../components/file-viewer/CanvasBeside';
import { useCanvasHost } from '../hooks/useCanvasHost';
import { useRateLimiter, useRateLimitCountdown } from '../hooks';
import { useUnifiedAttachments } from '../hooks/useUnifiedAttachments';
import { useUnifiedTabState } from '../hooks/useUnifiedTabState';
import { retrySend } from './chat/retrySend';
import { draftToRestore, draftWithCancelled } from './chat/draftToRestore';
import { cancelMessage } from './chat/cancelMessage';
import { useChatStreamingLifecycle } from '../hooks/useChatStreamingLifecycle';
import { useContextUsageRefresh } from '../hooks/contextUsage';
import { useVoiceConversation } from '../hooks/useVoiceConversation';
import { ChatHeader, ChatInput, TabView, AlertsPill } from './chat/components';
import { TabNoticeBar } from './chat/components/TabNoticeBar';
import { TaskStateLine } from './chat/components/TaskStateLine';
import { useTaskStates } from './chat/useTaskStates';
import { useStateNotifications } from './chat/useStateNotifications';
import { resetTabToNewSession as resetTabById } from './chat/resetTab';
import { tabNoticeStore, type NoticeTarget } from '../stores/tabNoticeStore';
import { terminalLocation } from '../stores/terminalLocation';
import { ATTACH_TERMINAL_EVENT } from '../stores/TerminalStore';
import { sendFollowed, sendMessage, answerQuestion, decidePermission, stopTurn, stopBackground, withComposerText, type TurnControlDeps } from './chat/turnControls';
// parseWorkPacket still used by ChatPage's dispatch (linked_context → work packet);
import { parseWorkPacket } from '../components/layout/todoWorkPacket';
import { setOverlayCtxBridge } from '../components/layout/overlayRegistry';
import { OverlayHost } from '../components/layout/OverlayHost';
import { invalidateOverlay, forgetChat, prefetchNav } from '../components/layout/overlayQueries';
// ToDo / Jobs & Runs / Pipeline / Pollinate + NewBrain overlays retired (M3+M4):
// all migrated to the OverlayHost registry (overlaySurfaces.tsx); dispatch reaches
// them via the ctx bridge (setOverlayCtxBridge below).
import { type ResumeTabInfo } from './chat/resumeTarget';
import { classifyWorkLanding, type LandingVerdict } from './chat/landPromptInTab';
import { SWARM_OUT_TAB_ID, hiveTabOf, isHiveTab, isSwarmOutTab, MAX_CHAT_TABS, normalChatMax, normalTabs } from './chat/swarmOut';
import { conductorDraft, handOffTodo } from './chat/todoHandOff';
import { swarmOutService } from '../services/swarmOut';
import { isDesktop } from '../services/tauri';
import { adoptSwarmHub, HUB_POLL_MS } from './chat/swarmHub';
import { backgroundAgentsStore } from '../stores/backgroundAgentsStore';
import { reloadRuns } from '../components/swarm-out/runsPoll';
import type { CloseState } from './chat/closeTabWork';
// The close judgment loads on the first close click: off the startup bundle.
const loadCloseWork = () => import('./chat/closeTabWork');

import type { CloseAsk } from './chat/components/CloseTabDialog';
// Shown only when a close is held: its own chunk, off the startup bundle.
const CloseTabDialog = lazy(() => import('./chat/components/CloseTabDialog').then((m) => ({ default: m.CloseTabDialog })));
import { isRemote, isRemoteId, startRelay, stopRelay } from '../services/remoteSession';
import { sessionWorkStore } from '../stores/sessionWorkStore';
import { RemoteContentContext } from './chat/remoteContentContext';
import { ChatTabContext } from './chat/chatTabContext';
import { ReadOnlyContext } from './chat/readOnlyContext';
import { GO_CHATS_EVENT, GO_SWARM_OUT_EVENT, goSwarmOut, publishMainPlace } from '../stores/mainPlaceStore';
import { PLACES, placeOf } from '../components/layout/navTable';
import { PAGE_HOME_EVENT } from '../components/layout/pageBar';
import { SwarmOutDashboard } from '../components/swarm-out/SwarmOutDashboard';
import { OPEN_SWARM_OUT_SETTINGS } from '../components/common/settingsEvents';
import { SWARM_OUT_CHAT, useSwarmOutChatWidth, chatColumnStyle } from '../components/swarm-out/SwarmOutChatResize';
import { ChatStrip, CHAT_STRIP_WIDTH, type StripState } from '../components/swarm-out/run/ChatStrip';
import { readRunPage, useRunPage } from '../components/swarm-out/run/openRunPage';
import { leaveForSession, type RunSession } from '../components/swarm-out/run/runSession';
import { SessionEmpty, type SessionGap } from '../components/swarm-out/run/SessionEmpty';
import { SessionHead } from '../components/swarm-out/run/SessionHead';
import { SwarmOutNewSession, newSessionBlock } from '../components/swarm-out/SwarmOutNewSession';
import { handOverWithRetry, noticeLongSession, planSwarmOutHandover, startSwarmOutFresh as startSwarmOutFreshImpl } from './chat/swarmOutFresh';
import { dispatchInjectChatInput, injectDispatchedPrompt } from './chat/injectChatInput';
import { canBindSessionToActiveTab } from './chat/sessionBinding';
import { planDispatchBackfill } from './chat/dispatchBackfill';
import { todosService } from '../services/todos';
import type { ToDo } from '../types/todo';
import { personCount, useAttentionQueue } from '../hooks/useAttentionQueue';
import RefreshContextModal from '../components/modals/RefreshContextModal';

import { mergeOlderMessages, toDisplayMessage } from './chat/utils';
import { STOP_TURN_EVENT } from './chat/turnZones';
import { EXPLORER_ATTACH_FILE, EXPLORER_ASK_ABOUT_FILE } from '../constants/explorerEvents';
import { CLAUDE_NATIVE_IMAGE_MIMES } from '../utils/fileClassification';

/**
 * Build the full injected prompt for a dispatched ToDo (B6 fix, run_937f5cc9).
 * A dispatched todo is a self-contained work packet — the injected chat prompt
 * must carry ALL of it (description + files + design docs + next step + acceptance
 * + blockers + notes), not just the title. Sections are omitted when empty, so a
 * bare todo (no linked context) degrades to just its title (old behavior).
 */
export function buildDispatchPrompt(todo: ToDo): string {
  const wp = parseWorkPacket(todo.linkedContext);
  const lines: string[] = [todo.title];
  if (todo.description) lines.push('', todo.description);
  const section = (label: string, items?: string[]) => {
    // Array.isArray guard: linkedContext is parsed JSON, so a hand-edited/malformed
    // DB row could put a scalar where an array is typed — never call .filter on it.
    const list = (Array.isArray(items) ? items : []).filter((s) => typeof s === 'string' && s.trim());
    if (list.length) lines.push('', `${label}:`, ...list.map((s) => `- ${s}`));
  };
  const line = (label: string, val?: string) => {
    if (val && val.trim()) lines.push('', `${label}: ${val.trim()}`);
  };
  if (wp) {
    section('Files to read/modify', wp.files);
    section('Design docs', wp.design_docs);
    section('Related commits', wp.commits);
    section('Related sessions', wp.sessions);
    section('Memory refs', wp.memory_refs);
    section('Blockers', wp.blockers);
    line('Next step', wp.next_step);
    line('Acceptance', wp.acceptance);
    line('Notes', wp.notes);
  }
  return lines.join('\n');
}

/** History pages are measured in USER TURNS (backend core/history_page), each
 *  turn whole: a turn is 2 to 2,000+ DB rows, so a row count is arbitrary. 20
 *  turns fill several screens; the backend caps a page at 100. "Older history
 *  remains" comes from the backend's X-Has-More header, never from a count. */
const INITIAL_TURNS = 20;
/** How often a Hive tab whose Hive does not answer asks again. */
const HIVE_ASK_AGAIN_MS = 20_000;
/** Turns per "load older" page while scrolling up. */
const OLDER_TURNS = 20;

/** Stable fallbacks for the list queries below. A `= []` default is a NEW array
 *  on every render while the query has no data, so any effect / memo depending on
 *  it re-runs every render: with the backend unreachable the default-agent effect
 *  looped (set error → refetch → fail → set error), ~17k commits in 4 s. */
const NO_AGENTS: Agent[] = [];
const NO_SKILLS: Awaited<ReturnType<typeof skillsService.list>> = [];
const NO_SESSIONS: ChatSession[] = [];

/** Convert a backend ChatMessage to the frontend Message shape. */

/** Move the old Swarm Out session's runs to the new one (the daemon checks they are the
 *  same person's); a failure after every try leaves them where they are, logged. */
function handOverSwarmOutRuns(from: string, to: string): void {
  void handOverWithRetry((f, t2) => swarmOutService.handOver(f, t2), from, to).then((moved) => {
    if (moved === null) console.warn('[swarm-out] runs not handed to the new session');
  });
}

export default function ChatPage() {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  // System-level toasts only (opening/landing in a tab failed); tab/session
  // events go to that tab's notices (stores/tabNoticeStore).
  const systemToasts = useSystemToasts();
  const { health } = useHealth();
  const { setActiveSessionMeta } = useSessionMeta();
  const { isLimited, getRemainingSeconds } = useRateLimiter();
  const chatRateLimitCountdown = useRateLimitCountdown({ getRemainingSeconds, endpoint: '/chat' });

  // Core chat state — streaming lifecycle delegated to extracted hook
  const [inputValue, setInputValue] = useState('');
  const [isExpanded, setIsExpanded] = useState(false);

  const [selectedAgentId, setSelectedAgentId] = useState<string | null>('default');
  const [isLoadingHistory, setIsLoadingHistory] = useState(false);
  const [messagesReady, setMessagesReady] = useState(false);
  const mountTimeRef = useRef(performance.now());

  // ── A2 liveness wiring (run_d2f25153) ──────────────────────────────────────
  // The loop-independent backend-liveness verdict, exposed to the SSE stall timer
  // (chat.ts) AND the per-tab MessageStore watchdog so NEITHER blind-cancels a
  // live-but-silent stream (Gate-1 Finding 1, single authority). health.status is
  // read through a ref so the verdict is LIVE when a timer fires minutes later —
  // a value captured at send time would be stale. deriveBackendLiveness pins the
  // mapping (connected/degraded→alive, disconnected→dead, initializing→unknown).
  const healthStatusRef = useRef(health.status);
  healthStatusRef.current = health.status;
  const isBackendLiveRef = useRef(() => deriveBackendLiveness(healthStatusRef.current));
  // onAffordance (Gate-2 HIGH fix): when an ALIVE backend has been silent past the
  // turn-liveness cap (ALIVE_REARM_CAP_MS), the terminators re-arm (never auto-kill
  // a live backend) — but daemon-liveness ≠ the SDK subprocess is still producing.
  // Without a VISIBLE signal the user is stranded on a silent spinner (the inverse
  // of the interrupt bug). Surface a keyed in-tab notice pointing at Stop, on the
  // tab whose stream went silent (never a top-right toast over another tab).
  const onStreamAffordanceRef = useRef((tabId: string | null | undefined) => {
    const tab = tabId ? tabMapRef.current.get(tabId) : undefined;
    tabNoticeStore.post(tab, tab?.sessionId, {
      id: 'stream-still-working',
      severity: 'info',
      message: t('ui.ChatPage.stillWorking'),
      autoDismissMs: 8000,
    });
  });
  /** Liveness options for one tab's stream: the affordance is bound to that tab. */
  const streamLivenessFor = useCallback(
    (tabId: string | null | undefined) => ({
      isBackendLive: isBackendLiveRef.current,
      onAffordance: () => onStreamAffordanceRef.current(tabId),
    }),
    [],
  );
  // Feed the registry once so every per-tab MessageStore watchdog consults the
  // SAME verdict; the registry binds the affordance to each store's own tabId.
  useEffect(() => {
    messageStoreRegistry.setDefaultLiveness(isBackendLiveRef.current, (tabId) => onStreamAffordanceRef.current(tabId));
  }, []);
  /** Per-tab draft text storage — NOT serialized to open_tabs.json to avoid large text writes. */
  const inputValueMapRef = useRef<Map<string, string>>(new Map());
  /** ToDo Dispatch (A2): append-only pending records whose target tab has no
   *  session_id yet — backfilled at first send, dropped per-tab after backfill or
   *  on tab close (bounds growth, Gate-2 MEDIUM #9). */
  const dispatchPendingRef = useRef<{ tabId: string; todoId: string; tabLabel: string }[]>([]);
  // The Swarm Out tab's session before its New session: its runs move to the new session
  // once that has an id (planSwarmOutHandover, in backfillDispatchForTab).
  const swarmOutHandoverRef = useRef<string | null>(null);
  // the restore from open_tabs.json is over (the Swarm Out tab's hub adoption waits for it)
  const tabsRestoredRef = useRef(false);
  // the restore put the saved tabs in place, or found none: a tab opened before that is
  // replaced by it, with what was sent in it
  const tabsPlacedRef = useRef(false);
  /** Ref mirror of isExpanded for synchronous reads in handleTabSelect (avoids dep array churn). */
  const isExpandedRef = useRef(isExpanded);
  isExpandedRef.current = isExpanded;
  const [hasMoreMessages, setHasMoreMessages] = useState(false);
  /** Per tab: does older history remain (X-Has-More of its last page)? A tab
   *  switch restores it from here; unknown → true, so scrolling up just asks. */
  const hasMoreByTabRef = useRef(new Map<string, boolean>());
  const [isLoadingOlderMessages, setIsLoadingOlderMessages] = useState(false);
  const [agentLoadError, setAgentLoadError] = useState<string | null>(null);

  // Per-tab permission loading guard — prevents double-click during API call.
  // Keyed by tabId so parallel tabs don't block each other.
  const permissionLoadingTabs = useRef(new Set<string>());
  const [deleteConfirmSession, setDeleteConfirmSession] = useState<ChatSession | null>(null);
  // R6b: pending close-confirmation for a STREAMING tab. Closing an idle tab
  // releases the backend slot silently; closing a streaming tab asks first so a
  // half-finished response isn't silently discarded.
  // A close the tab's remaining work holds (pages/chat/closeTabWork); busy while it is
  // judged again and its runs are handed to the Swarm Out tab. One close at a time:
  // closingRef is held from the click until the close is done or the dialog is dismissed,
  // and any close click meanwhile (this tab or another) does nothing.
  const [closeAsk, setCloseAsk] = useState<CloseAsk | null>(null);
  const [closeBusy, setCloseBusy] = useState(false);
  const closingRef = useRef(false);

  // File preview state
  const [previewFile, setPreviewFile] = useState<{ path: string; name: string } | null>(null);
  const [showRefreshModal, setShowRefreshModal] = useState(false);
  const [isRefreshing, setIsRefreshing] = useState(false);
  // The Hive session opened read-only (an accepted Swarm Out run: the Host proxy refuses
  // anything sent to it; design 2026-10-31-swarm-out-run-review §3.4). Its tab shows a
  // line instead of the input.
  const [readOnlyHiveSid, setReadOnlyHiveSid] = useState<string | null>(null);
  // The Hive session whose machine cannot be asked: closed for good after it handed its
  // work back (`ended`; `continued`: a correction went on in another session), or not
  // answering now (`unreachable`). What the tab shows is the copy this machine keeps, so a
  // line says so instead of the input. `closed`: the Host opens it no more (the run was
  // discarded or expired, or its machine closed and nothing is kept).
  const [offHive, setOffHive] = useState<{ sid: string; why: 'ended' | 'continued' | 'unreachable' | 'closed' } | null>(null);
  // The Hive session whose conversation could not be read: said in its place (SessionEmpty).
  const [unreadHiveSid, setUnreadHiveSid] = useState<string | null>(null);
  const offHiveRef = useRef(offHive);
  offHiveRef.current = offHive;
  /** Nothing can be sent to it any more: words left in its box can only be dropped. */
  const hiveOver = useCallback((sid: string | undefined): boolean => sid !== undefined
    && (readOnlyHiveSid === sid || (offHive?.sid === sid && offHive.why !== 'unreachable')), [readOnlyHiveSid, offHive]);

  // LayoutContext — attachment state removed (now in useUnifiedAttachments)

  // Data queries
  const { data: agents = NO_AGENTS } = useQuery({
    queryKey: ['agents'],
    queryFn: agentsService.list,
  });

  const { data: skills = NO_SKILLS } = useQuery({
    queryKey: ['skills'],
    queryFn: skillsService.list,
    enabled: messagesReady,
  });

  const { data: sessions = NO_SESSIONS, refetch: refetchSessions } = useQuery({
    queryKey: ['chatSessions', selectedAgentId],
    queryFn: () => chatService.listSessions(selectedAgentId || undefined),
    enabled: !!selectedAgentId && messagesReady,
  });

  const { data: agentWorkDir } = useQuery({
    queryKey: ['agentWorkDir', selectedAgentId],
    queryFn: () => agentsService.getWorkingDirectory(selectedAgentId!),
    enabled: !!selectedAgentId,
  });

  // Derived state
  const effectiveBasePath = agentWorkDir?.path;
  const selectedAgent = agents.find((a) => a.id === selectedAgentId);

  // Tab state management — unified hook (single source of truth)
  const {
    openTabs,
    activeTabId,
    addTab,
    addHiveTab,
    closeTab,
    selectTab,
    updateTabTitle,
    updateTabSessionId,
    setTabIsNew,
    removeInvalidTabs,
    tabStatuses,
    updateTabStatus,
    getTabState,
    updateTabState,
    tabMapRef,
    activeTabIdRef,
    restoreTab,
    initTabState,
    restoreFromFile,
    fetchMaxTabs,
    maxTabsInfo,
  } = useUnifiedTabState(selectedAgentId || 'default');

  // File attachment — unified hook replaces both useFileAttachment and LayoutContext.attachedFiles
  const { attachments, addFiles, addWorkspaceFiles, addTerminalText, removeAttachment, clearAll: clearAttachments,
    restoreAttachments, setCommentImages,
    isProcessing: isProcessingFiles, error: fileError, canAddMore } = useUnifiedAttachments(
    activeTabId, tabMapRef, selectedAgentId, effectiveBasePath
  );

  // ── Explorer → Chat custom event bridge ──────────────────────────────
  // Handles "Attach to Chat" and "Ask Swarm about this" from context menu.
  useEffect(() => {
    const handleAttach = (e: Event) => {
      const file = (e as CustomEvent).detail;
      if (file) addWorkspaceFiles([file]);
    };
    const handleAsk = (e: Event) => {
      const file = (e as CustomEvent).detail;
      if (file) {
        addWorkspaceFiles([file]);
        // Focus the chat input after a tick (allow React state update)
        requestAnimationFrame(() => {
          const input = document.querySelector<HTMLTextAreaElement>('[data-testid="chat-input"]');
          input?.focus();
        });
      }
    };
    window.addEventListener(EXPLORER_ATTACH_FILE, handleAttach);
    window.addEventListener(EXPLORER_ASK_ABOUT_FILE, handleAsk);
    return () => {
      window.removeEventListener(EXPLORER_ATTACH_FILE, handleAttach);
      window.removeEventListener(EXPLORER_ASK_ABOUT_FILE, handleAsk);
    };
  }, [addWorkspaceFiles]);

  // Same forward-ref pattern for the recovery_exhausted toast's "Start fresh
  // session" action — handleNewChat is defined below the hook call, so the hook
  // gets a stable wrapper that reads this ref.
  const startFreshRef = useRef<(tabId: string) => void>(() => {});
  // Same forward-ref pattern for the per-tab ToDo backfill (backfillDispatchForTab
  // is defined below the hook call): the hook's onTabSessionBound reads this ref.
  const backfillDispatchForTabRef = useRef<(tabId: string, sessionId: string) => void>(() => {});
  // Dedup guard: (tabId::sessionId) already backfilled — the active tab reaches
  // the backfill by two paths (callback + effect); dispatch each pair only once.
  const backfilledTabSessionsRef = useRef<Set<string>>(new Set());

  // Streaming lifecycle hook — owns messages, sessionId, pendingQuestion,
  // isStreaming, refs, and stream handler factories (Phase 0 extraction).
  // Tab state is now managed by useUnifiedTabState; unified hook methods
  // are passed as deps so stream handlers can read/write the Tab_Map.
  const {
    messages,
    setMessages,
    sessionId,
    setSessionId,
    pendingQuestion,
    setPendingQuestion,
    pendingPermissionRequestId,
    setPendingPermissionRequestId,
    isStreaming,
    isSending,
    setLocalSending,
    applyActivity,
    noteSend,
    syncQueuedBadges,
    rebindQueue,
    pendingStreamTabs,
    clearPendingStreamTab,
    bumpStreamingDerivation,
    incrementStreamGen,
    createStreamHandler,
    createCompleteHandler,
    createDisconnectHandler,
    createErrorHandler,
    contextWarning,
    setContextWarning,
    clearContextWarning: _clearContextWarning,
    refreshContextUsage,
    promptMetadata,
    setPromptMetadata,
    isWaitingForBusy,
    cancelBusyWait,
  } = useChatStreamingLifecycle({
    queryClient,
    getSession: (sid: string) => chatService.getSession(sid),
    getTabState,
    updateTabState,
    updateTabStatus,
    tabMapRef,
    activeTabIdRef,
    onStartFresh: (tabId: string) => startFreshRef.current(tabId),
    // Backfill a dispatched ToDo's session_id the moment its tab binds a session
    // — fires for BACKGROUND tabs too (the active-only effect misses those).
    // Decoupled: the hook fires this opaque callback; all ToDo logic stays here.
    onTabSessionBound: (tabId: string, boundSessionId: string) => backfillDispatchForTabRef.current(tabId, boundSessionId),
  });

  // Read-only is the run's, not how the tab was opened: whenever a Hive tab is shown
  // (opened from a card, a dispatch card, or restored after a restart), ask the runs
  // whether its run's session opens read-only.
  const activeHiveSid = isHiveTab(activeTabId) ? sessionId ?? null : null;
  useEffect(() => {
    if (!activeHiveSid) return undefined;
    let alive = true;
    swarmOutService.runs().then((d) => {
      if (!alive) return;
      const row = d.runs.find((r) => r.session_id === activeHiveSid);
      const ro = !!row?.actions?.some((a) => a.key === 'open_session' && a.variant === 'read_only');
      setReadOnlyHiveSid((cur) => (ro ? activeHiveSid : cur === activeHiveSid ? null : cur));
    }).catch(() => { /* keep what the opener said */ });
    return () => { alive = false; };
  }, [activeHiveSid]);

  // ─── Voice Conversation Mode ──────────────────────────────────────
  // Derive streaming text content from the last assistant message for TTS.
  const latestTextContent = useMemo(() => {
    for (let i = messages.length - 1; i >= 0; i--) {
      const m = messages[i];
      if (m.role === 'assistant' && m.content) {
        for (const block of m.content) {
          if (block.type === 'text' && block.text) return block.text;
        }
      }
    }
    return '';
  }, [messages]);

  // Ref for handleSendMessage to avoid circular dependency
  const handleSendMessageRef = useRef<() => void>(() => {});

  // Voice conversation orchestrator
  const voiceConversation = useVoiceConversation({
    sessionId: sessionId ?? null,
    onSendMessage: useCallback((text: string) => {
      // Direct ref mutation + synchronous call (handleSendMessage reads
      // inputValueRef.current synchronously).
      // Avoids the setTimeout race condition where React state updates
      // could interleave before the send reads inputValueRef.
      inputValueRef.current = text;
      setInputValue(text);
      handleSendMessageRef.current();
    }, [setInputValue]),
    isStreaming,
    latestTextContent,
    isResponseComplete: !isStreaming,
  });

  // NOTE: `lastAssistantIdx` and `lastResumeBoundaryIdx` were removed here in
  // Migration Step 1 — they are pure functions of `messages` and are now
  // computed internally by `TabView` (the only consumer of those indices).

  // Refs for frequently-changing values — stabilizes useCallback identity for
  // handleSendMessage (Req 7.1, 7.3). Without these, the callback would need
  // every volatile dep in its dependency array and re-create on every keystroke.
  const inputValueRef = useRef(inputValue);
  inputValueRef.current = inputValue;
  const attachmentsRef = useRef(attachments);
  attachmentsRef.current = attachments;
  // the tab the values here belong to: after a switch they are its until the next drawing
  // (a switch can run late: after a question to the person, or an answer of the backend)
  const pendingQuestionRef = useRef(pendingQuestion);
  pendingQuestionRef.current = pendingQuestion;
  const pendingPermissionRef = useRef(pendingPermissionRequestId);
  pendingPermissionRef.current = pendingPermissionRequestId;
  const drawnTabRef = useRef(activeTabId);
  drawnTabRef.current = activeTabId;
  const messagesRef = useRef(messages);
  messagesRef.current = messages;
  const openTabsRef = useRef(openTabs);
  openTabsRef.current = openTabs;
  const sessionIdRef = useRef(sessionId);
  sessionIdRef.current = sessionId;

  // Canvas host (bugs 2+3): ChatPage owns the Canvas because it owns the tabs.
  // Per-tab state (file/pin/mute/expand/manuallyOpen) + the swarm:open-file
  // listener + streaming-gated auto-surface + proprioception emits all live in
  // useCanvasHost, keyed by activeTabId. Rendered BELOW ChatHeader (JSX further
  // down) so Canvas visibly belongs to the current tab. Replaces the former
  // global Canvas state that lived in ThreeColumnLayout.
  const canvas = useCanvasHost({ activeTabId, sessionId, isStreaming });

  // Terminal location (docs/design/terminal-locations.md): publish the chat tab in
  // front so the terminal opens in its working repo; re-read that repo when a turn
  // ends (a run may have just been created or landed).
  useEffect(() => {
    terminalLocation.setActiveChat(activeTabId ?? null, sessionId ?? null);
  }, [activeTabId, sessionId]);
  const wasStreamingRef = useRef(isStreaming);
  useEffect(() => {
    if (wasStreamingRef.current && !isStreaming) void terminalLocation.refresh();
    wasStreamingRef.current = isStreaming;
  }, [isStreaming]);

  // Agent UI proprioception (SENSE): a request-time snapshot of the agent's own
  // UI — the sent-for tab's Canvas (which carries the open file, §3.1 of
  // canvas-proprioception.md) + which nav overlay is open. Built at send time by
  // editorContextFor (d) and serialized by toEditorContextPayload.
  // Which fullscreen nav overlay is open — read from the OverlayHost state
  //     authority (OverlayContext), NOT the legacy useActiveOverlayEvent singleton.
  //     Since every ALL_SHOW_EVENTS surface migrated to the host (M2–M4), the legacy
  //     singleton is only written by the now-unmounted legacy overlays → it is
  //     permanently null, which silently blanked BOTH the agent's SENSE payload
  //     (uiContext active_overlay) AND the AlertsPill/tab-switch BACK_TO_CHAT guard
  //     below. useOverlay() is the live source (ChatPage renders inside OverlayProvider).
  const { activeOverlay, openOverlay, setAgentId: setOverlayAgentId } = useOverlay();
  // Ref mirror for synchronous reads in handleTabSelect's overlay-close guard (avoids
  // dep-array churn on that hot path — same pattern as isExpandedRef).
  const activeOverlayRef = useRef(activeOverlay);
  activeOverlayRef.current = activeOverlay;
  // (d) SEND-TIME context (race fix, run_e45a04d3). Every send builds its
  //     editorContext HERE, reading the Canvas of the tab being sent for
  //     SYNCHRONOUSLY at send time (an async event mirror could lag a fast send).
  //     takeCanvasSnapshotFor has a STABLE identity and reads live
  //     state, so a send callback holding an old copy of this function still
  //     snapshots the right tab (a stale copy once reported another tab's Canvas).
  //     The tab id is REQUIRED so a send site cannot silently snapshot the active
  //     tab. The result is a local copy, so a background tab's Canvas cannot leak
  //     into another tab's request.
  //     The open file comes from that tab's Canvas too (one source; the global
  //     swarm:editor-file-changed mirror is gone), so a drained background-tab
  //     message carries ITS file. The overlay is global UI state (foreground).
  //     takeCanvasSnapshotFor hands over the tab's Canvas command results, so call
  //     this exactly once per request sent (the two send sites below).
  const takeCanvasSnapshotFor = canvas.takeCanvasSnapshotFor;
  const editorContextFor = useCallback((tabId: string | null): UiContextSnapshot => {
    const c = takeCanvasSnapshotFor(tabId);
    return {
      filePath: c?.file?.path ?? '',
      fileName: c?.file?.name ?? '',
      canvas: c,
      activeOverlay: activeOverlayRef.current,
    };
  }, [takeCanvasSnapshotFor]);

  // Terminal → chat: the text becomes this tab's terminal attachment chip (visible,
  // removable, travels with its message through queue / drain / resend), then the
  // chat input takes focus so the user can say what to do with it.
  useEffect(() => {
    const handler = (e: Event) => {
      const d = (e as CustomEvent<{ bufferTail?: string; cwd?: string }>).detail;
      if (!d?.bufferTail || !addTerminalText(d.bufferTail, d.cwd ?? '')) return;
      requestAnimationFrame(() =>
        document.querySelector<HTMLTextAreaElement>('textarea[data-chat-input]')?.focus());
    };
    window.addEventListener(ATTACH_TERMINAL_EVENT, handler);
    return () => window.removeEventListener(ATTACH_TERMINAL_EVENT, handler);
  }, [addTerminalText]);

  const agentSkills = selectedAgent?.allowAllSkills
    ? skills
    : selectedAgent?.allowedSkills
      ? skills.filter((s) => selectedAgent.allowedSkills.includes(s.folderName))
      : [];

  // An agent given plugin IDs uses the plugin-tier skills
  // (core.agent_defaults.expand_allowed_skills_with_plugins).
  const enableSkills = selectedAgent?.allowAllSkills || agentSkills.length > 0
    || (selectedAgent?.pluginIds?.length ?? 0) > 0;
  // Always enable MCP — the backend discovers MCP servers from
  // .claude/mcps/mcp-catalog.json and mcp-dev.json at session start.
  // load_mcp_config() safely returns empty dict when no servers are configured.
  const enableMCP = true;

  // Load session messages helper.
  // Uses a generation counter to discard stale results when multiple
  // loadSessionMessages calls race (e.g. rapid tab switches, restart restore).
  const loadGenRef = useRef(0);
  const loadSessionMessages = useCallback(async (sid: string) => {
    const thisGen = ++loadGenRef.current;
    // ── Phase Gate (MessageStore) ──
    // If the active tab's store is streaming, DB fetch would overwrite
    // in-progress content. Skip entirely — reconcile will run on endStreaming().
    const currentTabForGate = activeTabIdRef.current;
    if (currentTabForGate) {
      const tabForGate = tabMapRef.current.get(currentTabForGate);
      if (tabForGate?.isStreaming) {
        console.log('[ChatPage] loadSessionMessages skipped — tab is streaming', { sid });
        return;
      }
    }
    setIsLoadingHistory(true);
    try {
      const page = await chatService.getSessionMessagesPage(sid, INITIAL_TURNS);
      const sessionMessages = page.messages;
      // Async guard: discard if a newer load was started while we awaited
      if (loadGenRef.current !== thisGen) return;
      // Tab-switch guard: discard if active tab changed during the async fetch
      // (prevents session A's messages from being applied to tab B)
      if (activeTabIdRef.current !== currentTabForGate) return;
      // Phase guard (post-fetch): streaming may have started during the async fetch
      const postFetchTab = activeTabIdRef.current ? tabMapRef.current.get(activeTabIdRef.current) : null;
      if (postFetchTab?.isStreaming) {
        console.log('[ChatPage] loadSessionMessages discarded (streaming started during fetch)', { sid });
        return;
      }
      const formattedMessages: Message[] = sessionMessages.map(toDisplayMessage);
      if (isRemote(sid)) setUnreadHiveSid(null);
      setMessages(formattedMessages);
      setSessionId(sid);
      setPendingQuestion(null);
      setHasMoreMessages(page.hasMore);
      if (activeTabIdRef.current) hasMoreByTabRef.current.set(activeTabIdRef.current, page.hasMore);
      // Sync loaded messages back into the tab map so subsequent tab switches
      // don't see empty messages and re-fetch unnecessarily.
      const currentTabId = activeTabIdRef.current;
      if (currentTabId) {
        const tab = tabMapRef.current.get(currentTabId);
        if (tab && tab.sessionId === sid && !tab.isStreaming) {
          tab.messages = formattedMessages;
          // Seed the store too — keep store and tabState.messages in sync so the
          // store→React sync effect doesn't later clobber React with an empty
          // snapshot on the next tab switch. seedFromLoad (NOT replace): several of
          // loadSessionMessages's call sites are not gated on an empty store
          // (session-open/task-drag/active-restore), so a persist-lagged shorter
          // paginated row must NOT clobber a fuller just-streamed last-assistant
          // already in the store — the source of TabView rescue (b). (OT01 Scope B,
          // run_2aea0237; more-complete-wins guard reused from the reconcile path.)
          messageStoreRegistry.getOrCreate(currentTabId).seedFromLoad(formattedMessages);
        }
      }
    } catch (error) {
      if (loadGenRef.current !== thisGen) return; // stale — discard
      if (isRemote(sid)) setUnreadHiveSid(sid);
      console.error('Failed to load session messages:', error);
    } finally {
      if (loadGenRef.current === thisGen) {
        setIsLoadingHistory(false);
        setMessagesReady(true);
      }
    }
  }, [setMessages, setSessionId, setPendingQuestion, setIsLoadingHistory]);

  // Re-reconcile a tab's view from the authoritative DB content. Used when a
  // stream was force-cleared but the inline DB-recovery fetch failed (backend
  // unreachable) — leaving a frozen partial response. Uses store.replace (not
  // reconcile) so the temp streaming placeholder is dropped, not duplicated.
  // Guarded against streaming (replace is a no-op mid-stream).
  const reconcileTabFromDb = useCallback(async (tabId: string) => {
    const tab = tabMapRef.current.get(tabId);
    if (!tab || !tab.sessionId || tab.isStreaming) return;
    const sid = tab.sessionId;
    try {
      const msgs = (await chatService.getSessionMessagesPage(sid, INITIAL_TURNS)).messages;
      const tabNow = tabMapRef.current.get(tabId);
      // Guards: tab gone, session changed, or streaming restarted during fetch.
      if (!tabNow || tabNow.sessionId !== sid || tabNow.isStreaming) return;
      const formatted: Message[] = msgs.map(toDisplayMessage);
      const store = messageStoreRegistry.getOrCreate(tabId);
      if (store.phase !== 'idle') return;
      store.replace(formatted);
      // Bridge: sync store → tabState for legacy readers
      tabNow.messages = store.messages;
      tabNow._dbReconcileFailed = false;
      if (tabId === activeTabIdRef.current) {
        setMessages(formatted);
        setSessionId(sid);
      }
      console.log(`[ChatPage] Recovery reconcile succeeded for tab ${tabId} (${formatted.length} msgs)`);
    } catch (err) {
      // Still unreachable — keep _dbReconcileFailed=true so the next
      // backend-recovered event retries.
      console.warn(`[ChatPage] Recovery reconcile retry failed for tab ${tabId}:`, err);
    }
  }, [tabMapRef, activeTabIdRef, setMessages, setSessionId]);

  // Content reconcile (no-loss): MERGE the tab's view with authoritative DB
  // content using MessageStore.reconcile → _applyMerge. Unlike reconcileTabFromDb
  // (store.replace, for frozen-partial recovery), this is boundary-aware and
  // append-or-update by id, so it SURFACES responses the backend persisted while
  // the SSE stream was detached (Stop / kill / cold-resume / daemon restart)
  // WITHOUT re-introducing scrolled-past prior-session history (the regression the
  // old `messages.length === 0` gate was guarding against — now handled by
  // _applyMerge's resume-boundary + DB-wins-by-id logic). Idempotent; phase-gated
  // (no-op while streaming); fully error-guarded (never aborts the live stream).
  const mergeTabFromDb = useCallback(async (tabId: string, force = false) => {
    const tab = tabMapRef.current.get(tabId);
    // `force` bypasses the isStreaming gate — used ONLY by the foreground-resume
    // reconcile AFTER the backend has confirmed (via streaming-state) that this
    // session is no longer streaming, so it cannot clobber a genuinely live stream.
    if (!tab || !tab.sessionId || (tab.isStreaming && !force)) return;
    const sid = tab.sessionId;
    try {
      const msgs = (await chatService.getSessionMessagesPage(sid, INITIAL_TURNS)).messages;
      const tabNow = tabMapRef.current.get(tabId);
      // Re-guard: tab gone, session changed, or streaming restarted during fetch.
      if (!tabNow || tabNow.sessionId !== sid || (tabNow.isStreaming && !force)) return;
      const store = messageStoreRegistry.getOrCreate(tabId);
      // reconcile() is a no-op (queues a thunk) while phase==='streaming'. On the
      // force path the store may still be stuck in 'streaming' (the App-Nap bug),
      // so end it first — the backend is confirmed idle, the turn is over.
      if (force) store.endStreaming();
      store.reconcile(msgs);
      // Bridge store → tabState cache for legacy readers.
      tabNow.messages = store.messages;
      if (tabId === activeTabIdRef.current) setMessages(store.messages);
    } catch (err) {
      // Keep current in-memory messages; the next backend-recovered / reconcile
      // tick retries. Never clear the tab on a failed reconcile.
      console.warn(`[ChatPage] mergeTabFromDb failed for tab ${tabId}:`, err);
    }
  }, [tabMapRef, activeTabIdRef, setMessages]);

  // Auto-resend a swallowed question (option A): a CONNECTION-PHASE send that
  // exhausted its ~7s reconnect budget while the backend was down (e.g. a ~60s
  // daemon redeploy) is flagged with _pendingResendOnRecovery by the streaming
  // error handler. When health flips back, re-issue the SAME stream via the tab's
  // stored retryStreamFn so the question isn't silently lost. Returns true if a
  // resend was started (caller then SKIPS mergeTabFromDb for this tab — the merge
  // would only re-surface DB content, which has no response for a question that
  // never reached the backend). Tab-scoped per isolation Principles 1/3/4/8:
  // retryStreamFn re-resolves the tab's OWN sessionId and reuses the same
  // assistant placeholder id.
  const resendTabOnRecovery = useCallback((tabId: string): boolean => {
    const tab = tabMapRef.current.get(tabId);
    if (!tab || !tab._pendingResendOnRecovery || !tab.retryStreamFn || tab.isStreaming || tab.localSending) {
      return false;
    }
    // Clear the flag + bump the attempt count ATOMICALLY before resending so a
    // duplicate 'backend-recovered' event can't double-fire the same resend.
    tab._pendingResendOnRecovery = false;
    tab._pendingResendAttempts = (tab._pendingResendAttempts ?? 0) + 1;
    const asstId = tab._pendingResendAssistantId;
    tab._pendingResendAssistantId = undefined;

    // Strip the error placeholder so the fresh response lands in a clean bubble
    // (retryStreamFn writes streamed tokens to this same assistant id). The store
    // is idle here (onError called endStreaming), so replace() applies immediately.
    if (asstId) {
      const store = messageStoreRegistry.get(tabId);
      if (store) {
        const cleaned = store.messages.map((m) =>
          m.id === asstId ? { ...m, content: [], isError: false } : m,
        );
        store.replace(cleaned);
        tab.messages = store.messages;
        if (tabId === activeTabIdRef.current) setMessages(store.messages);
      }
    }

    // Fresh attempt — reset reconnection bookkeeping so the new stream's error
    // handler treats it as connection-phase again.
    tab.reconnectionAttempt = 0;
    tab.isReconnecting = false;
    tab.hasReceivedData = false;

    // Mark THIS tab streaming (explicit tabId per Principle 1) and re-initiate.
    setLocalSending(true, tabId);
    updateTabStatus(tabId, 'streaming');
    try {
      const newAbort = tab.retryStreamFn();
      tab.abortController = {
        abort: () => { newAbort(); },
        signal: { aborted: false },
      } as unknown as AbortController;
      console.log(
        `[ChatPage] Backend recovered — auto-resent swallowed question for tab ${tabId} (attempt ${tab._pendingResendAttempts}/${2})`,
      );
      return true;
    } catch (err) {
      console.warn(`[ChatPage] Auto-resend failed for tab ${tabId}:`, err);
      setLocalSending(false, tabId);
      updateTabStatus(tabId, 'error');
      return false;
    }
  }, [tabMapRef, activeTabIdRef, setMessages, setLocalSending, updateTabStatus]);

  // Backend recovery: when health transitions disconnected → connected,
  // useHealthMonitor dispatches 'swarm:backend-recovered'. We clear
  // any error state on the active tab and re-sync messages (the last
  // assistant response may be truncated if the backend restarted mid-stream).
  useEffect(() => {
    const handleBackendRecovered = () => {
      const activeId = activeTabIdRef.current;
      if (!activeId) return;
      const tabState = tabMapRef.current.get(activeId);
      if (!tabState) return;
      tabState.reconnectionAttempt = 0;
      tabState.isReconnecting = false;
      // AUTO-RESEND (option A) takes precedence over merge: if this tab's
      // connection-phase send was swallowed during the outage, re-issue it.
      // mergeTabFromDb would only surface DB content, which has no response for
      // a question that never reached the backend.
      // A Hive tab is never re-sent: its message may already have reached the Hive
      // through the proxy, and a second send would run a second turn there (design §4).
      if (isHiveTab(activeId) || !resendTabOnRecovery(activeId)) {
        // CONTENT RECONCILE (root-cause fix): on reconnect, the backend may have
        // produced & persisted responses while the SSE stream was detached (it
        // keeps running post-disconnect). Previously we SKIPPED refetch whenever a
        // tab had any in-memory messages → those responses were stuck in the DB and
        // never displayed ("前端好多没 response"). Now:
        //   - empty tab → full load (loadSessionMessages)
        //   - non-empty, non-streaming tab → safe MERGE (mergeTabFromDb / _applyMerge)
        // The merge is boundary-aware, so it does NOT re-surface scrolled-past
        // prior-session history (the bug the old gate guarded against).
        if (tabState.sessionId && !tabState.isStreaming) {
          if (!tabState.messages || tabState.messages.length === 0) {
            loadSessionMessages(tabState.sessionId);
            console.log(`[ChatPage] Backend recovered — active tab ${activeId}, full load (empty state)`);
          } else {
            mergeTabFromDb(activeId);
            console.log(`[ChatPage] Backend recovered — active tab ${activeId}, content reconcile (merge)`);
          }
        }
      }
      // Reconcile EVERY other non-streaming tab from DB too — background tabs also
      // lose responses during a disconnect window.
      for (const [tabId, ts] of tabMapRef.current.entries()) {
        if (tabId === activeId) continue; // handled above
        // Background tab with a swallowed question → resend first (never a Hive tab).
        if (!isHiveTab(tabId) && resendTabOnRecovery(tabId)) continue;
        if (!ts.sessionId || ts.isStreaming) continue;
        if (ts._dbReconcileFailed) {
          // Frozen-PARTIAL tab whose earlier force-clear fetch failed: use the
          // replace-based recovery (drops the stale placeholder, clears the flag).
          reconcileTabFromDb(tabId);
        } else {
          // Otherwise: safe content merge (surfaces disconnect-window responses).
          mergeTabFromDb(tabId);
        }
      }
    };
    window.addEventListener('swarm:backend-recovered', handleBackendRecovered);
    return () => window.removeEventListener('swarm:backend-recovered', handleBackendRecovered);
  }, [loadSessionMessages, reconcileTabFromDb, mergeTabFromDb, resendTabOnRecovery]);


  // Foreground-resume reconcile (OT01 recurrence — App Nap stale store).
  // macOS App Nap throttles requestAnimationFrame AND setTimeout AND suspends
  // SSE reading on a backgrounded Tauri WebView. A tab that streamed while the
  // window was backgrounded can land with its MessageStore stuck behind the
  // backend (which kept running and persisting to the DB) and isStreaming
  // falsely true → the !isStreaming gate makes mergeTabFromDb skip → the tab
  // renders frozen on its last pre-background snapshot (verified: session
  // 98610bf9 — store showed 1 Read, DB had 60+ messages).
  //
  // On foreground we: (1) flush EVERY store (drain App-Nap-throttled rAF/timeout
  // notifications so the React mirror catches up to store content), and (2) for
  // the active tab, ask the backend whether the session is STILL streaming. The
  // backend is the SOLE authority on streaming-ness, so this can NEVER clobber a
  // live stream: only when the backend reports NOT-streaming do we clear the
  // stale flag and force-reconcile the authoritative DB content into the store.
  useEffect(() => {
    const onForeground = async () => {
      if (document.hidden) return;
      // (1) Drain throttled notifications across all tabs (cheap, always safe).
      messageStoreRegistry.flushAll();
      // (2) Active-tab backend-truth reconcile.
      const activeId = activeTabIdRef.current;
      if (!activeId) return;
      const tab = tabMapRef.current.get(activeId);
      if (!tab?.sessionId) return;
      try {
        const sid = tab.sessionId;
        const readAt = Date.now();   // ordered like the reconcile poll (applyActivity)
        const state = await chatService.getStreamingState();
        const entry = state[sid];
        const now = tabMapRef.current.get(activeId);
        if (!now || now.sessionId !== sid) return;   // the tab moved on
        // the backend's activity is the bee (docs/design/chat-turn-liveness.md S3);
        // a seq older than what the tab holds is ignored there
        if (entry?.activity) applyActivity(activeId, entry.activity, entry.activitySeq);
        // A turn is live by the tab's newest news (this read, or a push that came
        // after it was sent): the flush above suffices, don't touch.
        if (now.isStreaming || now.localSending) return;
        if (!entry && now.activityAt !== undefined && now.activityAt >= readAt) return;
        // No turn: force-merge the DB content the throttled stream may have missed.
        updateTabStatus(activeId, 'idle');
        await mergeTabFromDb(activeId, true);
        console.log(`[ChatPage] Foreground reconcile — active tab ${activeId} re-synced from DB (backend idle)`);
      } catch {
        // Backend unreachable — leave state as-is; backend-recovered handles it.
      }
    };
    document.addEventListener('visibilitychange', onForeground);
    window.addEventListener('focus', onForeground);
    return () => {
      document.removeEventListener('visibilitychange', onForeground);
      window.removeEventListener('focus', onForeground);
    };
  }, [mergeTabFromDb, applyActivity, updateTabStatus]);

  // Load older messages for infinite scroll (paginated)
  const loadOlderMessages = useCallback(async () => {
    if (!sessionId || !hasMoreMessages || isLoadingOlderMessages) return;
    const activeId = activeTabIdRef.current;
    const store = activeId ? messageStoreRegistry.get(activeId) : null;
    // Current displayed messages — the store is authoritative for the active
    // TabView; fall back to the shared mirror only if there is no store.
    const current = store?.messages ?? messagesRef.current;
    // The cursor must be a real DB row: a local-only system divider (resume
    // boundary, a compaction divider with no DB row) that sorted to index 0
    // would make the backend return an empty page and stop paging for good.
    const oldestMessage = current.find((m) => m.role !== 'system') ?? current[0];
    if (!oldestMessage) return;

    setIsLoadingOlderMessages(true);
    try {
      const olderPage = await chatService.getSessionMessagesPage(sessionId, OLDER_TURNS, oldestMessage.id);
      const olderMessages = olderPage.messages;
      setHasMoreMessages(olderPage.hasMore);
      if (activeId) hasMoreByTabRef.current.set(activeId, olderPage.hasMore);
      // Seam merge: if the agent response straddles the page boundary, the
      // last older message and first current message are both assistant —
      // merge them so it renders as one bubble (backend can't merge across fetches).
      const merged = mergeOlderMessages(olderMessages.map(toDisplayMessage), current);
      // Route the prepended history through the active tab's STORE — the
      // keep-mounted TabView renders from its own store, not the shared
      // `messages`. replace() is a no-op during streaming (guarded). Also keep
      // the per-tab cache + shared mirror in sync for non-display consumers.
      if (store && store.phase !== 'streaming') {
        store.replace(merged);
      }
      if (activeId) {
        const tab = tabMapRef.current.get(activeId);
        if (tab) tab.messages = merged;
      }
      setMessages(merged);
    } finally {
      setIsLoadingOlderMessages(false);
    }
  }, [sessionId, hasMoreMessages, isLoadingOlderMessages]);

  // Insert optimistic message(s) through the MessageStore — the single source
  // of truth. initTabState eagerly creates a per-tab store and the store→React
  // sync effect treats it as authoritative; a setMessages-only write gets
  // clobbered by the (empty/stale) snapshot, AND the assistant placeholder
  // never reaches the store, so streaming updateLast() (keyed by message id)
  // silently no-ops every delta. Routing every optimistic insert through the
  // store fixes both. Falls back to React state only when there is no tab id.
  const insertOptimisticMessages = useCallback(
    (tabId: string | null | undefined, msgs: Message[]) => {
      const store = tabId ? messageStoreRegistry.getOrCreate(tabId) : null;
      if (store) {
        store.appendMany(msgs);
      } else {
        setMessages((prev) => [...prev, ...msgs]);
      }
    },
    [setMessages],
  );

  // Handle new chat — clear store first, then React state (subscription will sync)
  const handleNewChat = useCallback(() => {
    const tabId = activeTabIdRef.current;
    if (tabId) {
      const store = messageStoreRegistry.get(tabId);
      if (store) {
        // End streaming phase first so replace() isn't a no-op
        if (store.phase === 'streaming') store.endStreaming();
        store.replace([]);
      }
    }
    setMessages([]);
    setSessionId(undefined);
    setPendingQuestion(null);
  }, [activeTabIdRef]);

  /** Reset ONE tab, named by id, to a new session (history stays server-side).
   *  Unlike handleNewChat it never resolves "the active tab": the tab's store and
   *  tabMapRef entry are reset directly, and the React mirrors are touched only
   *  when that tab is the active one at this moment. */
  const resetTabToNewSession = useCallback((tabId: string) => {
    const { isActive } = resetTabById(tabMapRef.current, tabId, activeTabIdRef.current, updateTabState);
    if (isActive) {
      setMessages([]);
      setSessionId(undefined);
      setPendingQuestion(null);
    }
  }, [tabMapRef, updateTabState, activeTabIdRef, setMessages, setSessionId, setPendingQuestion]);

  /** Live tab lookup for the notice bar (render-time session + click-time re-check). */
  const getNoticeTarget = useCallback(
    (tabId: string): NoticeTarget | undefined => tabMapRef.current.get(tabId),
    [tabMapRef],
  );


  // Handle new session - creates new tab with "New Session" title (Req 2.2, 2.3)
  // Fix 6: Save current tab state before creating new tab, initialize new tab in per-tab map
  // Fix 7: Guard against exceeding dynamic max tabs limit
  const handleNewSession = useCallback(() => {
    if (!selectedAgentId) return;
    // The pinned Swarm Out tab has its own slot; only the user's tabs count.
    const mine = normalTabs(tabMapRef.current.values()).length;
    if (mine >= normalChatMax(maxTabsInfo.chatMax)) {
      systemToasts.tabLimitReached(mine >= MAX_CHAT_TABS);
      return;
    }
    // Save current React state into the active tab's map entry before switching.
    // Same streaming guard as handleTabSelect — don't overwrite authoritative tabMapRef.
    const currentTabId = activeTabIdRef.current;
    if (currentTabId && tabMapRef.current.has(currentTabId)) {
      const currentTab = tabMapRef.current.get(currentTabId)!;
      const isTabStreaming = currentTab.isStreaming;
      updateTabState(currentTabId, {
        ...(!isTabStreaming ? { messages: messagesRef.current, sessionId: sessionIdRef.current } : {}),
        pendingQuestion: null,
      });
      // the unsent draft stays with its tab, as on every other switch
      inputValueMapRef.current.set(currentTabId, inputValueRef.current);
    }
    const newTab = addTab(selectedAgentId);
    initTabState(newTab!.id, []);
    setInputValue('');
    setMessages([]);
    setSessionId(undefined);
    setPendingQuestion(null);
    setPendingPermissionRequestId(null);
    setContextWarning(null);
    setLocalSending(false, newTab!.id); // New tab is not streaming
    setIsExpanded(false); // New tab always starts in compact mode
  }, [selectedAgentId, addTab, initTabState, tabMapRef, updateTabState, activeTabIdRef, setLocalSending, setContextWarning, maxTabsInfo.chatMax, systemToasts, setInputValue]);

  // Handle tab selection - switches active tab and loads session messages (Req 1.6)
  // Fix 6: Save current tab state, restore target tab state from per-tab map
  const handleTabSelect = useCallback(async (tabId: string) => {
    const tab = openTabs.find(t => t.id === tabId);
    if (!tab) return;

    // Overlay-close guard (the "tab-switch BACK_TO_CHAT guard" the comment at the
    // activeOverlay effect names): with the overlay now mounted BELOW the tab strip
    // (2026-08-06 relocate), the tab strip is clickable under an open overlay — so a
    // tab click must first return to chat, else the tab switches invisibly UNDER the
    // scrim. Mirrors the AlertsPill guard. Ref read = no dep-array churn on this path.
    if (activeOverlayRef.current) window.dispatchEvent(new CustomEvent(BACK_TO_CHAT_EVENT));

    // Save current React state into the active tab's map entry before switching.
    // IMPORTANT: messages and sessionId are NOT written back — the stream handler
    // updates tabMapRef synchronously (authoritative), while messagesRef lags
    // behind React's async commit cycle. Overwriting would lose recent stream data.
    // A second switch before the first was drawn saves nothing: the first did, and what React
    // holds is still the tab before it.
    const currentTabId = activeTabIdRef.current;
    if (currentTabId && currentTabId === drawnTabRef.current && tabMapRef.current.has(currentTabId)) {
      const currentTab = tabMapRef.current.get(currentTabId)!;
      // Only write messages/sessionId for IDLE tabs (React state is authoritative).
      // For streaming tabs, tabMapRef is already up-to-date from the stream handler.
      const isTabStreaming = currentTab.isStreaming;
      updateTabState(currentTabId, {
        ...(!isTabStreaming ? { messages: messagesRef.current, sessionId: sessionIdRef.current } : {}),
        pendingQuestion: pendingQuestionRef.current,
        pendingPermissionRequestId: pendingPermissionRef.current,
        isExpanded: isExpandedRef.current,
      });
      inputValueMapRef.current.set(currentTabId, inputValueRef.current);
    }
    // a Hive session still being read is not waited for once it is left
    if (currentTabId !== tabId && isHiveTab(currentTabId)) {
      loadGenRef.current++;
      setIsLoadingHistory(false);
      setMessagesReady(true);
    }

    selectTab(tabId);
    
    // Try to restore from per-tab map first (authoritative)
    const restored = restoreTab(tabId);
    if (restored) {
      // Restore React state from the unified tab map
      const tabState = getTabState(tabId);
      if (tabState) {
        // If the tab has a sessionId but empty messages (e.g. after app restart,
        // hydrateTab sets messages=[]), load messages from the backend API
        // instead of displaying the empty array.
        // GUARD: Skip API reload for streaming tabs — their messages are being
        // accumulated in tabMapRef by the stream handler. Reloading would
        // overwrite in-flight content with stale DB data.
        if (tabState.sessionId && tabState.messages.length === 0 && !tabState.isStreaming) {
          setSessionId(tabState.sessionId);
          // Root 3 / 3A: restore the tab's own pending question (not null) — a
          // hydrated background tab that received an AskUserQuestion must stay
          // answerable on switch-back, not be silently cleared.
          setPendingQuestion(tabState.pendingQuestion ?? null);
          setContextWarning(tabState.contextWarning ?? null);
          // (Compaction notice is now a persistent in-stream system message appended
          // directly to the tab's MessageStore by the stream hook — no switch-back
          // restore needed; the message is already in this tab's stream.)
          setPromptMetadata(tabState.promptMetadata ?? null);
          setIsExpanded(tabState.isExpanded ?? false);
          setInputValue(inputValueMapRef.current.get(tabId) ?? '');
          bumpStreamingDerivation();
          setPendingPermissionRequestId(null);
          if (tabStatuses[tabId] === 'complete_unread') {
            updateTabStatus(tabId, 'idle');
          }
          loadSessionMessages(tabState.sessionId);
          return;
        }
        // Defensive store seed — POPULATE an empty store, never CLOBBER a
        // populated one. This was previously an UNCONDITIONAL
        // `store.replace(tabState.messages)` — the reverse-flow half of the
        // reconcile-gap split-brain: it overwrote a store that already held
        // authoritative (streamed/loaded) content with a staler tabState.messages
        // mirror, truncating the visible reply. The empty-guard inverts the
        // semantics: the store is the authority.
        //
        // NOTE (verified run_9db9f987): the cold-restore path does NOT reach here
        // — a hydrated tab has messages=[] (hydrateTab) and returns early at the
        // `messages.length===0` branch above via loadSessionMessages (which seeds
        // the store at line ~417). And tab-close destroys store + tabState
        // together (ChatPage:823 / useUnifiedTabState:685-687), so a populated
        // tabState never coexists with an empty store mid-session. This guard is
        // therefore a near-dead belt-and-suspenders for the rare case where a
        // store was emptied but its tabState retained content — kept (not deleted)
        // so store-only render can never blank such a tab. Synchronous
        // length-check + replace (no await between) → no TOCTOU. Streaming skipped
        // (store authoritative; replace() is a phase-gated no-op anyway).
        if (!tabState.isStreaming) {
          const switchStore = messageStoreRegistry.getOrCreate(tabId);
          if (switchStore.messages.length === 0 && tabState.messages.length > 0) {
            switchStore.replace(tabState.messages);
          }
        }
        setMessages(tabState.messages);
        setSessionId(tabState.sessionId);
        setPendingQuestion(tabState.pendingQuestion);
        setPendingPermissionRequestId(tabState.pendingPermissionRequestId ?? null);
        setContextWarning(tabState.contextWarning ?? null);
        // (Compaction notice is now a persistent in-stream system message in the
        // tab's MessageStore — no switch-back toast restore needed.)
        setPromptMetadata(tabState.promptMetadata ?? null);
        setIsExpanded(tabState.isExpanded ?? false);
        setInputValue(inputValueMapRef.current.get(tabId) ?? '');
        // Restore what the tab's last page said about older history; a tab
        // never paged here (preloaded) may have more, so let scrolling up ask.
        setHasMoreMessages(hasMoreByTabRef.current.get(tabId) ?? tabState.messages.length > 0);
        // isStreaming derivation automatically reflects target tab's state
        // from tabMapRef — no need to call setLocalSending which would corrupt
        // the source tab's streaming state. Just bump to re-derive.
        bumpStreamingDerivation();

        // Mark this switch as handled — prevents the sync-active-tab effect
        // from redundantly calling setMessages with the same data (extra render).
        tabSelectHandledRef.current = true;
      }
      // Restore per-tab pending permission state from tabMapRef
      const targetTabState = getTabState(tabId);
      setPendingPermissionRequestId(targetTabState?.pendingPermissionRequestId ?? null);
      // Fix 8: Clear unread indicator when switching to a tab with 'complete_unread' status
      if (tabStatuses[tabId] === 'complete_unread') {
        updateTabStatus(tabId, 'idle');
      }
      return;
    }
    
    // Not in map — load from API or initialize fresh
    activeTabIdRef.current = tabId;
    setPendingPermissionRequestId(null);
    setContextWarning(null);
    bumpStreamingDerivation(); // re-derive isStreaming for new active tab
    if (tab.sessionId) {
      // New tab with existing session — load from API with async guard
      const loadedTabId = tabId; // capture for closure
      setIsLoadingHistory(true);
      try {
        // The latest page only, like every other open path: a long session is
        // tens of MB (97df0539: 12,136 rows / 19.6MB); older pages load on scroll.
        const page = await chatService.getSessionMessagesPage(tab.sessionId, INITIAL_TURNS);
        const sessionMessages = page.messages;
        // Async guard: only apply if user hasn't switched away during the load
        if (activeTabIdRef.current !== loadedTabId) return;
        // Phase guard: streaming may have started during the async fetch
        const tabAfterFetch = tabMapRef.current.get(loadedTabId);
        if (tabAfterFetch?.isStreaming) return;
        const formattedMessages: Message[] = sessionMessages.map(toDisplayMessage);
        // Initialize the tab in the per-tab map now that we have data; the tab's
        // MessageStore is the writer (seedFromLoad), React mirrors it
        initTabState(loadedTabId, formattedMessages);
        updateTabState(loadedTabId, { sessionId: tab.sessionId });
        const loadedStore = messageStoreRegistry.getOrCreate(loadedTabId);
        loadedStore.seedFromLoad(formattedMessages);
        setMessages(loadedStore.messages);
        setSessionId(tab.sessionId);
        setHasMoreMessages(page.hasMore);
        hasMoreByTabRef.current.set(loadedTabId, page.hasMore);
      } catch (error) {
        console.error('Failed to load session messages:', error);
      } finally {
        if (activeTabIdRef.current === loadedTabId) {
          setIsLoadingHistory(false);
        }
      }
      setPendingQuestion(null);
    } else {
      // Brand new tab — initialize empty
      setMessages([]);
      setSessionId(undefined);
      setPendingQuestion(null);
      initTabState(tabId, []);
    }
  }, [openTabs, selectTab, restoreTab, getTabState, initTabState, updateTabState, activeTabIdRef, tabMapRef, tabStatuses, updateTabStatus, setContextWarning]);

  // R6b: shared close+release routine. Runs the FULL frontend cleanup, closes
  // the tab, then fires a best-effort backend slot release. Both the idle path
  // and the streaming-confirm path call this — keeping them identical prevents
  // dropping a cleanup step (Gate-1 finding #4). `force` is true only when the
  // user confirmed closing a STREAMING tab (server routes that through the
  // generation-safe interrupt path).
  const doCloseTab = useCallback((tabId: string, sessionId: string | undefined, force: boolean) => {
    // Clean up pendingStreamTabs entry for this tab (prevents stale entries)
    clearPendingStreamTab(tabId);
    // Clean up per-tab draft text to prevent unbounded memory growth
    inputValueMapRef.current.delete(tabId);
    forgetCanvasComments(tabList(tabId));
    // Clean up any unfilled ToDo dispatch records for this tab (Gate-2 MEDIUM #9:
    // a closed tab's session never materializes → its record would leak forever).
    dispatchPendingRef.current = dispatchPendingRef.current.filter((p) => p.tabId !== tabId);

    // Destroy MessageStore for this tab (cleanup timers, listeners, prevent leak)
    messageStoreRegistry.destroy(tabId);

    // (This tab's in-tab notices are dropped by closeTab → tabNoticeStore.clearTab.)

    // Let closeTab handle map deletion + auto-create of last tab.
    // closeTab also aborts the tab's in-flight stream (abortController.abort);
    // the backend turn keeps running to its own end (a disconnect no longer
    // stops it), so an unforced release below skips the still-active unit; once
    // idle it is freed by slot eviction or the idle TTL (Gate-1 finding #5a).
    // Do NOT call cleanupTabState before closeTab — it deletes the tab
    // from the map, causing closeTab to early-return and skip the
    // "auto-create new tab when last one is closed" logic.
    closeTab(tabId);

    // A Hive tab holds no local slot (its session runs on the Hive): there is nothing
    // to release here; this window's hold on the Host relay is dropped instead. The
    // run itself goes on on the Hive.
    if (isHiveTab(tabId)) {
      if (sessionId) {
        stopRelay(sessionId).catch((err) => {
          console.warn('[handleTabClose] Failed to stop the Hive relay:', err);
        });
      }
    } else if (sessionId) {
      // Fire-and-forget backend slot release (R6b). Frees the concurrency slot
      // without deleting messages. Guarded on sessionId — a brand-new tab has
      // sessionId === undefined and nothing to release.
      chatService.releaseSession(sessionId, force).catch((err) => {
        console.warn('[handleTabClose] Failed to release backend session:', err);
      });
    }

    // If closing the last tab, closeTab auto-creates a fresh one.
    // Reset React state so the welcome screen shows instead of stale messages.
    const newActiveId = activeTabIdRef.current;
    if (newActiveId && newActiveId !== tabId) {
      const newTab = tabMapRef.current.get(newActiveId);
      if (newTab && !newTab.sessionId && newTab.messages.length === 0) {
        setMessages([]);
        setSessionId(undefined);
        setPendingQuestion(null);
        setContextWarning(null);
        setPendingPermissionRequestId(null);
        setIsExpanded(false);
      }
    }
  }, [closeTab, clearPendingStreamTab, tabMapRef, activeTabIdRef, setMessages, setSessionId, setPendingQuestion, setContextWarning, setPendingPermissionRequestId, setIsExpanded]);

  // Handle tab close - removes tab, handles last-tab case (Req 3.3)
  // R6b: closing a local tab releases its backend slot. A tab that still works holds the
  // close (pages/chat/closeTabWork): a streaming response or running background agents →
  // confirm (closing stops them); Hive runs its session answers for that have not landed
  // → the close hands them to the Swarm Out tab's session first, or is refused (a Swarm
  // Run's parts, no Swarm Out session to take them). Idle → close silently.
  // The Hive tab is closed by leaving it (closeHiveTab): no confirm and no slot release (its
  // run goes on on the Hive); doCloseTab drops this window's relay hold instead.
  const tabStreaming = useCallback((tabId: string): boolean => {
    const tab = tabMapRef.current.get(tabId);
    return !!(tab?.isStreaming || tab?.localSending || pendingStreamTabs.has(tabId));
  }, [pendingStreamTabs, tabMapRef]);

  // The tab as it is now, read again at each step of a close (closeTabWork.evaluateClose).
  const closeState = useCallback((tabId: string): CloseState => {
    const sid = tabMapRef.current.get(tabId)?.sessionId;
    return { sessionId: sid, streaming: tabStreaming(tabId), agents: backgroundAgentsStore.get(sid),
      heir: tabMapRef.current.get(SWARM_OUT_TAB_ID)?.sessionId };
  }, [tabMapRef, tabStreaming]);

  const handleTabClose = useCallback((tabId: string) => {
    // not in the strip: Swarm Out is pinned, a Hive session is left from its own head
    if (isSwarmOutTab(tabId) || isHiveTab(tabId)) return;
    if (closingRef.current) return;
    closingRef.current = true;
    void (async () => {
      let asked = false;
      try {
        const { evaluateClose } = await loadCloseWork();
        const ev = await evaluateClose(() => closeState(tabId));
        if (!tabMapRef.current.has(tabId)) return;            // closed meanwhile
        if (ev.verdict.kind === 'close') {
          doCloseTab(tabId, ev.sessionId, false);
          return;
        }
        setCloseAsk({ action: 'close', tabId, tabTitle: tabMapRef.current.get(tabId)?.title ?? '', sessionId: ev.sessionId,
          work: ev.work, verdict: ev.verdict });
        asked = true;
      } finally {
        if (!asked) closingRef.current = false;                 // else held until the dialog ends
      }
    })();
  }, [closeState, doCloseTab, tabMapRef]);

  const endCloseAsk = useCallback(() => {
    setCloseAsk(null);
    closingRef.current = false;
  }, []);

  // A session deleted from the history is judged by its runs only (the delete confirm
  // covers the rest), with the Swarm Out tab's session as their heir.
  const deleteState = useCallback((sid: string | undefined): CloseState => ({
    sessionId: sid, streaming: false, agents: [], heir: tabMapRef.current.get(SWARM_OUT_TAB_ID)?.sessionId,
  }), [tabMapRef]);
  // The delete itself (set below, where its helpers are): rejects on a refusal.
  const deleteSessionNowRef = useRef<(sid: string) => Promise<void>>(async () => {});

  /** Delete from the history: open runs of the session → the same dialog as a close
   *  (hand them to Swarm Out, then delete; or refused); none → the plain delete confirm.
   *  *refused*: the backend just refused this delete for open runs, so a read that sees
   *  none holds it with that said (closeTabWork.heldByRefusal), never the same confirm
   *  again. A judgment that fails falls back to the plain confirm: the backend still
   *  refuses a delete with open runs. One close or delete at a time (closingRef). */
  const startDeleteSession = useCallback((s: ChatSession, refused = false) => {
    if (closingRef.current) return;
    closingRef.current = true;
    void (async () => {
      let asked = false;
      try {
        const { evaluateClose, heldByRefusal } = await loadCloseWork();
        const judged = await evaluateClose(() => deleteState(s.id));
        const ev = refused ? heldByRefusal(judged) : judged;
        if (ev.verdict.kind === 'close' || ev.verdict.kind === 'confirm') {
          setDeleteConfirmSession(s);
          return;
        }
        setCloseAsk({ action: 'delete', tabId: '', tabTitle: s.title ?? '', sessionId: s.id,
          work: ev.work, verdict: ev.verdict });
        asked = true;
      } catch (error) {
        console.error('Failed to judge the delete:', error);
        if (!refused) setDeleteConfirmSession(s);
      } finally {
        if (!asked) closingRef.current = false;
      }
    })();
  }, [deleteState]);

  // The person confirmed the close: judged again now (closeTabWork.confirmClose), the runs
  // handed over first when there are any, and the tab closed only when its session answers
  // for no open run; otherwise the dialog shows what holds it now.
  const confirmCloseTab = useCallback(async () => {
    const ask = closeAsk;
    if (!ask || closeBusy || ask.verdict.kind === 'block') return;
    const shown = ask.verdict;
    setCloseBusy(true);
    let outcome;
    try {
      const { confirmAsk } = await loadCloseWork();
      outcome = await confirmAsk(ask, shown, {
        closeState, deleteState,
        tabOpen: (id) => tabMapRef.current.has(id),
        stillWorking: (id, sid) => tabStreaming(id) || backgroundAgentsStore.get(sid).some((a) => a.status === 'running'),
        closeTab: doCloseTab,
        deleteSession: (sid) => deleteSessionNowRef.current(sid),
      });
    } catch (error) {
      console.error('Failed to close or delete:', error);
      endCloseAsk();
      document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message: t('chat.closeTab.actionFailed',
        'That did not work. The tab or session is unchanged; try again.') } }));
      return;
    } finally {
      setCloseBusy(false);
    }
    if (ask.verdict.kind === 'handover') reloadRuns();
    // an 'ask' never carries 'close' (confirmClose closes then); the check narrows the type
    if (outcome.kind !== 'ask' || outcome.ev.verdict.kind === 'close') {
      endCloseAsk();
      return;
    }
    setCloseAsk({ ...ask, sessionId: outcome.ev.sessionId, work: outcome.ev.work, verdict: outcome.ev.verdict,
      failed: outcome.failed });
  }, [closeAsk, closeBusy, closeState, deleteState, doCloseTab, endCloseAsk, t, tabMapRef, tabStreaming]);

  // ToDo Dispatch ①→② (A2, run_5088b841). APPEND-ONLY record of dispatches whose
  // target tab has no session_id yet — backfilled at the tab's first send (the
  // :1542 sessionId→tabMap effect). Append-only (NOT a mutable map) so two
  // dispatches to the same tab before send can't silently overwrite each other
  // (Gate-1 HIGH). Each entry filled exactly once (filled flag).

  // Shared landing helpers (run_754fe3e8): the 3 handlers below used to each
  // re-implement build-tabs → resolveResumeTarget → toast → draft-guard. That
  // prefix now lives in the PURE classifyLanding (pages/chat/landPromptInTab.ts);
  // this thin wrapper turns a `blocked` verdict into the ONE toast per reason
  // (streaming gets its own text), parametrized only by the action verb.
  const tabsSnapshot = useCallback((): ResumeTabInfo[] =>
    Array.from(tabMapRef.current.values()).map((t) => ({
      id: t.id, sessionId: t.sessionId, status: t.status, isStreaming: t.isStreaming || t.localSending,
    })), [tabMapRef]);

  // Swarm Out chat column width (drag its left edge to widen it to the left).
  const swarmOutChat = useSwarmOutChatWidth();

  const landingToast = useCallback((v: Extract<LandingVerdict, { kind: 'blocked' }>, verb: string): void => {
    let message: string;
    if (v.reason === 'draft') {
      message = `This tab has an unsent draft — send or clear it, or open a new tab, then ${verb}.`;
    } else if (v.reason === 'occupied') {
      // Dispatch convergence: at cap and the only idle tab holds a conversation we
      // won't wipe. User must free a slot rather than lose that history. For a
      // single-tab user (chatMax===1) "close a tab" sounds like a dead end — tell
      // them closing their only tab is safe (closeTab auto-respawns an empty one).
      message = normalChatMax(maxTabsInfo.chatMax) === 1
        ? `This tab holds a conversation — closing it starts a fresh one (a new empty tab opens automatically). Close it, then ${verb}.`
        : `All ${normalChatMax(maxTabsInfo.chatMax)} tab(s) are busy — close a tab, then ${verb}.`;
    } else if (v.reason === 'busy') {
      // Never leak the raw machine status token (e.g. "permission_needed") to the
      // user. Map to a human phrase + the right action. A completed/errored tab is
      // NOT "busy" and cannot be "finished" — it just needs closing/replacing.
      switch (v.busyStatus) {
        case 'streaming':
          message = `The current tab is still streaming a response — wait for it to finish (or close a tab), then ${verb}.`;
          break;
        case 'waiting_input':
          message = `The current tab is waiting for your input — answer or close it (or open a new tab), then ${verb}.`;
          break;
        case 'permission_needed':
          message = `The current tab is waiting for a permission decision — resolve or close it (or open a new tab), then ${verb}.`;
          break;
        case 'complete_unread':
          message = `The current tab has an unread response — open a new tab (or close this one), then ${verb}.`;
          break;
        case 'error':
          message = `The current tab is in an error state — close it (or open a new tab), then ${verb}.`;
          break;
        default:
          message = `The current tab is busy — finish or close it (or open a new tab), then ${verb}.`;
      }
    } else { // cap
      message = `All ${normalChatMax(maxTabsInfo.chatMax)} tab(s) are busy — close a tab (or wait for one to finish), then ${verb}.`;
    }
    systemToasts.promptCannotLand(message);
  }, [systemToasts, maxTabsInfo.chatMax]);

  const activeTabHasDraft = useCallback((): boolean =>
    inputValueRef.current.trim().length > 0 || attachmentsRef.current.length > 0,
    [inputValueRef, attachmentsRef]);

  // A background tab's unsent draft lives in inputValueMapRef (saved on tab switch); comments
  // that wait for its first message are one too.
  const tabHasDraft = useCallback((tabId: string): boolean =>
    (inputValueMapRef.current.get(tabId) ?? '').trim().length > 0 || tabHasComments(tabId),
    [inputValueMapRef]);

  // Dispatch a todo into a chat tab: land via the shared resolver (newtab /
  // reuse-current / needs-close — never focus, a todo is new work), inject its
  // text (not auto-sent), write the dead snapshot, and (when the tab already has
  // a session) set dispatched_session_id now; else defer to first-send backfill.
  // Returns true if it landed (caller auto-closes the overlay), false on needs-close.
  // Execute a fresh-work landing verdict (dispatch = new work, so mode is only ever
  // reuse or newtab — focus is impossible for a sentinel key). Seeds the target tab
  // empty and returns its id, or null if a newtab race lost the last slot. Shared by
  // the two dispatch handlers (todo + jobprompt); resume does NOT use this (its
  // body loads a session, not an empty tab).
  const setupDispatchTarget = useCallback(
    (verdict: Extract<LandingVerdict, { kind: 'land' }>): string | null => {
      if (verdict.mode === 'reuse') {
        const targetTabId = verdict.tabId;
        // Reuse of a NON-active tab happens only from the Swarm Out tab, into an empty
        // idle user tab (classifyWorkLanding). Save the outgoing tab's React state the
        // way handleTabSelect does, then make the target active, so the mirror resets
        // below apply to the target and not to the Swarm Out conversation.
        const currentTabId = activeTabIdRef.current;
        if (currentTabId && currentTabId !== targetTabId && tabMapRef.current.has(currentTabId)) {
          const currentTab = tabMapRef.current.get(currentTabId)!;
          updateTabState(currentTabId, {
            ...(!currentTab.isStreaming ? { messages: messagesRef.current, sessionId: sessionIdRef.current } : {}),
            pendingQuestion,
            pendingPermissionRequestId,
            isExpanded: isExpandedRef.current,
          });
          inputValueMapRef.current.set(currentTabId, inputValueRef.current);
          selectTab(targetTabId);
        }
        initTabState(targetTabId, []);
        updateTabState(targetTabId, { sessionId: undefined });
        setSessionId(undefined);
        setMessages([]);
        return targetTabId;
      }
      // newtab
      const newTab = addTab(selectedAgentId || 'default');
      if (!newTab) {
        systemToasts.allTabsBusy();
        return null;
      }
      initTabState(newTab.id, []);
      return newTab.id;
    },
    [initTabState, updateTabState, setSessionId, setMessages, addTab, selectedAgentId, systemToasts,
      activeTabIdRef, tabMapRef, pendingQuestion, pendingPermissionRequestId, selectTab],
  );

  // ToDo ids whose hand-off to the conductor is in flight (pages/chat/todoHandOff).
  const todoHandOffsRef = useRef<Set<string>>(new Set());

  // A ToDo the person chose to do in a chat tab themselves (the ToDo page's second
  // action, next to handing it to Swarm Out): the full work packet lands in a free chat
  // tab's input, unsent, and the tab is recorded on the ToDo. Refused (false, a toast)
  // when every tab is busy or a draft is in the way. Also the last fallback of
  // handleDispatchTodo when there is no Swarm Out tab at all.
  const handleDispatchTodoToTab = useCallback((todo: ToDo): boolean => {
    // Sentinel key never matches an open session → focus branch unreachable (a todo
    // is new work). Dispatch opts INTO the draft guard (reuse would clobber a draft).
    const verdict = classifyWorkLanding(
      `__dispatch__${todo.id}`, tabsSnapshot(), maxTabsInfo.chatMax, activeTabIdRef.current ?? undefined,
      { hasDraft: activeTabHasDraft(), applyDraftGuard: true, allowReuseCurrent: false },
      tabHasDraft,
    );
    if (verdict.kind === 'blocked') { landingToast(verdict, 'Dispatch'); return false; }

    const targetTabId = setupDispatchTarget(verdict);
    if (targetTabId == null) return false;

    const userTabs = normalTabs(openTabsRef.current);
    const tabIdx = userTabs.findIndex((t) => t.id === targetTabId);
    const tabLabel = `Tab ${tabIdx >= 0 ? tabIdx + 1 : userTabs.length}`;
    const existingSid = tabMapRef.current.get(targetTabId)?.sessionId;
    // Build the FULL work packet as the injected prompt (B6 fix, run_937f5cc9):
    // dispatching used to inject only todo.title, silently dropping the files /
    // design docs / next step / acceptance the drawer promised — the user reviewed
    // a rich packet and got a one-line title. Now we assemble the whole packet so
    // the agent lands with all context. Falls back to just the title when there's
    // no linked context (parity with old behavior for a bare todo).
    dispatchInjectChatInput({ text: buildDispatchPrompt(todo), focus: true, autoSend: false });
    // Snapshot: tab_label + timestamp now; session_id now if the tab already has
    // one (reuse-current of a tab that previously sent), else backfill at send.
    void todosService.dispatch(todo.id, tabLabel, existingSid).catch(() => {/* non-fatal */});
    if (!existingSid) {
      // Drop any prior unsent dispatch record for this tab (superseded — newest
      // wins), then record this one. Bounds growth + keeps newest-wins semantics.
      dispatchPendingRef.current = dispatchPendingRef.current.filter((p) => p.tabId !== targetTabId);
      dispatchPendingRef.current.push({ tabId: targetTabId, todoId: todo.id, tabLabel });
    }
    return true;
  }, [tabsSnapshot, maxTabsInfo.chatMax, activeTabIdRef, activeTabHasDraft, tabHasDraft, landingToast,
    setupDispatchTarget, tabMapRef]);

  const handleDispatchTodo = useCallback((todo: ToDo): boolean => {
    // Dispatch hands the ToDo to the dispatch conductor, the Swarm Out session, which
    // decides where it runs (pages/chat/todoHandOff, backend core/todo_handoff): no tab
    // has to be free, and the overlay stays open. Only with no Swarm Out tab at all
    // (it is pinned, so not in the app) does the packet land in a chat tab
    // (handleDispatchTodoToTab, also the person's own "do it in a chat tab" action).
    const handedOff = handOffTodo(todo, tabMapRef.current.get(SWARM_OUT_TAB_ID)?.sessionId, {
      handOff: (id, sid, packet) => todosService.handOff(id, sid, packet),
      packet: buildDispatchPrompt,
      done: (queued) => { systemToasts.todoHandedOff(queued); void invalidateOverlay(queryClient, 'todo'); },
      failed: (already) => systemToasts.todoHandOffFailed(already),
      inFlight: todoHandOffsRef.current,
    });
    if (handedOff !== null) return handedOff;
    // The Swarm Out tab has no session yet: the packet goes into its input, after what
    // is typed there, for the person to send (it starts the session). Written into the
    // tab's stored draft before switching, which the switch restores; no other tab used.
    if (tabMapRef.current.has(SWARM_OUT_TAB_ID)) {
      const text = conductorDraft(todo, buildDispatchPrompt(todo));
      if (activeTabIdRef.current === SWARM_OUT_TAB_ID) {
        dispatchInjectChatInput({ text, focus: true, append: true });
      } else {
        const draft = (inputValueMapRef.current.get(SWARM_OUT_TAB_ID) ?? '').replace(/\s+$/, '');
        inputValueMapRef.current.set(SWARM_OUT_TAB_ID, draft ? `${draft}\n\n${text}` : text);
        void handleTabSelect(SWARM_OUT_TAB_ID);
      }
      void todosService.dispatch(todo.id, 'Swarm Out').catch(() => {/* non-fatal */});
      return true;   // the person is taken to Swarm Out to send it
    }

    return handleDispatchTodoToTab(todo);
  }, [systemToasts, queryClient, handleTabSelect, inputValueMapRef, tabMapRef, activeTabIdRef,
    handleDispatchTodoToTab]);

  // Land an arbitrary prompt into a chat tab (Jobs & Runs overlay: create/pause/
  // edit/delete → chat, since s_job-manager owns user-jobs.yaml integrity).
  // Mirrors handleDispatchTodo's tab-landing (Gate-1 #7): a bare window
  // swarm:inject-chat-input no-ops with no active chat tab — the ChatInput
  // listener only sets the ACTIVE tab's input, it doesn't create/switch tabs.
  // So we resolve+activate a tab FIRST, THEN inject. Returns true if it landed.
  const handleDispatchJobPrompt = useCallback((prompt: string, opts?: { autoSend?: boolean }): boolean => {
    if (!tabsPlacedRef.current) {
      document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message: t('ui.ChatPage.tabsLoading') } }));
      return false;
    }
    // Same fresh-work landing as todo (sentinel key, opt into the draft guard).
    const verdict = classifyWorkLanding(
      `__jobprompt__${prompt.slice(0, 24)}`, tabsSnapshot(), maxTabsInfo.chatMax, activeTabIdRef.current ?? undefined,
      { hasDraft: activeTabHasDraft(), applyDraftGuard: true, allowReuseCurrent: false },
      tabHasDraft,
    );
    if (verdict.kind === 'blocked') { landingToast(verdict, 'Dispatch'); return false; }

    if (setupDispatchTarget(verdict) == null) return false;
    // Tab is now active — inject the prompt. Filled and left for the user, unless the
    // caller passes autoSend (a person's explicit "send now" click, e.g. Need You ↑).
    injectDispatchedPrompt(prompt, opts);
    return true;
  }, [tabsSnapshot, maxTabsInfo.chatMax, activeTabIdRef, activeTabHasDraft, tabHasDraft, landingToast, setupDispatchTarget, t]);

  // Resume a session from All Chats into a chat tab.
  // Pure decision (resolveResumeTarget) + real execution via handleTabSelect —
  // agent switch + message load happen ONLY after we hold the target tab, so a
  // streaming tab is never left in the old half-state. Returns whether it
  // landed; the overlay closes only on true (all-busy → toast + stay open).
  const handleResumeSession = useCallback((session: ChatSession): boolean => {
    // Resume passes the REAL session id (can hit focus) and does NOT opt into the
    // draft guard — it never had one, and adding it would change behavior (Gate-1).
    const verdict = classifyWorkLanding(
      session.id, tabsSnapshot(), maxTabsInfo.chatMax, activeTabIdRef.current ?? undefined,
      { hasDraft: false, applyDraftGuard: false, allowReuseCurrent: true },
      tabHasDraft,
    );
    if (verdict.kind === 'blocked') { landingToast(verdict, 'Resume'); return false; }

    // focus: the session is already open with its messages loaded — switching
    // to it goes through handleTabSelect (it IS in the captured openTabs).
    if (verdict.mode === 'focus') {
      void handleTabSelect(verdict.tabId);
      return true;
    }
    const decision = verdict; // mode: 'reuse' | 'newtab' — its own load-session body below

    // reuse / newtab: agent switch happens BEFORE we activate, but AFTER the
    // decision — never leaving a streaming tab half-loaded (the old bug). We do
    // NOT call handleTabSelect here: it reads a `useMemo(openTabs)` snapshot that
    // does not yet contain a just-added tab (bump only schedules a re-render), so
    // it would silently no-op. Instead we mirror handleNewSession: save the
    // outgoing tab, seed the target's session + empty store via initTabState,
    // selectTab (tabMapRef-based, not openTabs), and let the sync-active-tab
    // effect load the session (it fires on activeTabId change for a tab with a
    // sessionId + empty messages).
    if (session.agentId) setSelectedAgentId(session.agentId);

    // Save current React state into the outgoing active tab (skip messages for a
    // streaming tab — tabMapRef is authoritative there).
    const currentTabId = activeTabIdRef.current;
    if (currentTabId && tabMapRef.current.has(currentTabId)) {
      const currentTab = tabMapRef.current.get(currentTabId)!;
      updateTabState(currentTabId, {
        ...(!currentTab.isStreaming ? { messages: messagesRef.current, sessionId: sessionIdRef.current } : {}),
        pendingQuestion,
      });
    }

    let targetTabId: string;
    if (decision.mode === 'reuse') {
      // The active idle tab, cleared + reused (the only reuse we allow — never a
      // background idle tab with a different session; A2 Gate-1 CRITICAL fix).
      targetTabId = decision.tabId;
    } else {
      const newTab = addTab(session.agentId || selectedAgentId || 'default');
      if (!newTab) {
        // Race: cap reached between decision and addTab → treat as busy.
        systemToasts.allTabsBusy();
        return false;
      }
      targetTabId = newTab.id;
    }

    // Seed the target tab: empty its messages via initTabState (which also
    // clears the tab's MessageStore — a raw `tab.messages = []` would leave the
    // reused tab's store showing the PREVIOUS session until the load resolves).
    initTabState(targetTabId, []);
    updateTabSessionId(targetTabId, session.id);

    // Load the target tab. When targetTabId is already the active tab,
    // selectTab(sameId) is a React no-op → activeTabId never changes → the
    // sync-active-tab effect early-returns (prevActiveTabIdRef===activeTabId) →
    // the session would never load (blank tab). So load DIRECTLY in that case.
    //
    // This direct-load branch is hit by BOTH: (a) reuse into the active idle tab
    // (the ordinary case when chatMax===1), AND (b) newtab — because addTab()
    // sets activeTabIdRef SYNCHRONOUSLY, so a freshly-added tab is already the
    // active tab by the time we get here. The selectTab() branch below is
    // therefore reached ONLY by reuse into a NON-active idle tab (chatMax>1).
    // Do NOT "simplify" this to always-selectTab: that reintroduces the no-op.
    if (targetTabId === activeTabIdRef.current) {
      setSessionId(session.id);
      setMessages([]);
      setPendingQuestion(null);
      void loadSessionMessages(session.id);
    } else {
      selectTab(targetTabId); // activeTabId change → sync effect loads the session
    }
    return true;
  }, [tabsSnapshot, tabHasDraft, tabMapRef, maxTabsInfo.chatMax, landingToast, systemToasts, handleTabSelect, updateTabSessionId,
      addTab, initTabState, selectTab, updateTabState, activeTabIdRef, messagesRef, sessionIdRef, pendingQuestion,
      selectedAgentId, loadSessionMessages]);

  // ── The Hive tab (docs/design/2026-10-29-swarm-out-hive-session-tab.md §4) ──

  /** Close the Hive tab `tabId`. Shown, it gives way to the dispatch chat first, the way a
   *  tab is left: that chat's draft, scroll and prompt come back with it. */
  const closeHiveTab = useCallback((tabId: string) => {
    const sid = tabMapRef.current.get(tabId)?.sessionId;
    if (activeTabIdRef.current === tabId) void handleTabSelect(SWARM_OUT_TAB_ID);
    doCloseTab(tabId, sid, false);
  }, [tabMapRef, activeTabIdRef, handleTabSelect, doCloseTab]);

  /** Start (or join) the Host relay of the Hive tab `tabId`. The tab is named before
   *  the await: a 404 (not a session this Host dispatched) closes that tab only, never
   *  one opened since. A closed session keeps its tab: its place says why (SessionEmpty). */
  const startHiveRelay = useCallback((tabId: string, sid: string) => {
    startRelay(sid).then((r) => {
      if (tabMapRef.current.get(tabId)?.sessionId === sid) {
        const wasAway = offHiveRef.current?.sid === sid && offHiveRef.current.why === 'unreachable';
        setOffHive(r.ended ? { sid, why: r.continued ? 'continued' : 'ended' } : null);
        // back again: the kept copy gives way to the Hive's own answer
        if (wasAway && activeTabIdRef.current === tabId) void loadSessionMessages(sid);
      }
    }).catch((err) => {
      // The api client answers an ApiError (statusCode); a raw axios error has response.status.
      const e = err as { statusCode?: number; response?: { status?: number } };
      const status = e?.statusCode ?? e?.response?.status;
      if ((status === 404 || status === 409) && tabMapRef.current.get(tabId)?.sessionId === sid) {
        closeHiveTab(tabId);
        // 409: a session of this machine holds the run's id (core/swarm_out_remote.COLLIDES)
        const key = status === 409 ? 'swarmOut.hiveTab.collides' : 'swarmOut.hiveTab.notDispatched';
        document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message: t(key) } }));
        return;
      }
      // 410: the run was discarded or expired, or nothing is kept of it (CLOSED, ENDED); the
      // Host answers 502 only while no relay of the session is connected
      if ((status === 410 || status === 502) && tabMapRef.current.get(tabId)?.sessionId === sid) {
        setOffHive({ sid, why: status === 410 ? 'closed' : 'unreachable' });
      }
      console.warn('[ChatPage] Hive relay start failed:', err);
    });
  }, [closeHiveTab, tabMapRef, activeTabIdRef, loadSessionMessages, t]);
  // The relay lost its Hive, or it never answered: ask why, and again until it is known. A
  // round that ended (the run handed its work back while its tab is open) turns the tab
  // read-only; a Hive that is back gets its input back.
  const activeRelayDown = useSyncExternalStore(sessionWorkStore.subscribe,
    () => !!activeHiveSid && sessionWorkStore.get().bySession.get(activeHiveSid)?.unreachable === true);
  const activeOff = offHive !== null && offHive.sid === activeHiveSid ? offHive.why : null;
  const askHive = activeOff === 'unreachable' || (activeOff === null && activeRelayDown);
  useEffect(() => {
    if (!askHive || !activeHiveSid || !activeTabId) return undefined;
    const ask = () => startHiveRelay(activeTabId, activeHiveSid);
    if (activeRelayDown) ask();
    const timer = setInterval(ask, HIVE_ASK_AGAIN_MS);
    return () => clearInterval(timer);
  }, [askHive, activeRelayDown, activeHiveSid, activeTabId, startHiveRelay]);
  // For the mount-only restore effect, which must call the current one.
  const startHiveRelayRef = useRef(startHiveRelay);
  startHiveRelayRef.current = startHiveRelay;

  // what the session at the right was called there: a kept one is named by it
  const hiveNameRef = useRef('');
  /** Whether a session other than *sid* is open and keeps its place because its box holds words
   *  or files not sent: says which run's it is. */
  const heldByDraft = useCallback((sid: string): boolean => {
    const old = hiveTabOf(tabMapRef.current.values());
    if (!old || old.sessionId === sid || hiveOver(old.sessionId)) return false;
    if (!(old.id === activeTabIdRef.current ? activeTabHasDraft() : tabHasDraft(old.id) || old.attachments.length > 0)) return false;
    document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message: t('swarmOut.hiveTab.draft', { run: hiveNameRef.current || old.title }) } }));
    return true;
  }, [tabMapRef, activeTabIdRef, hiveOver, activeTabHasDraft, tabHasDraft, t]);

  /** Open a dispatched run's Hive session in the Hive tab: select it when it is already
   *  there, refuse while the Hive tab holds a draft, else close the old Hive tab and
   *  open a new one (a new tab id, so the old tab's late callbacks find no tab). */
  const showHiveSession = useCallback((sid: string, title: string, readOnly: boolean) => {
    // Only a session the proxy accepts can be a Hive tab (addHiveTab refuses the rest):
    // checked first, so nothing of the current tabs changes for one it would refuse.
    if (!isRemoteId(sid)) return;
    const map = tabMapRef.current;
    const old = hiveTabOf(map.values());
    if (old && old.sessionId === sid) {
      setReadOnlyHiveSid(readOnly ? sid : null);
      void handleTabSelect(old.id);
      startHiveRelay(old.id, sid);     // its machine may have closed since the tab opened
      return;
    }
    if (heldByDraft(sid)) return;
    // Save the outgoing tab's React state the way handleTabSelect does (not when it is
    // the old Hive tab: that one is closed below).
    const currentTabId = activeTabIdRef.current;
    if (currentTabId && currentTabId === drawnTabRef.current && currentTabId !== old?.id && map.has(currentTabId)) {
      const currentTab = map.get(currentTabId)!;
      updateTabState(currentTabId, {
        ...(!currentTab.isStreaming ? { messages: messagesRef.current, sessionId: sessionIdRef.current } : {}),
        pendingQuestion: pendingQuestionRef.current,
        pendingPermissionRequestId: pendingPermissionRef.current,
        isExpanded: isExpandedRef.current,
      });
      inputValueMapRef.current.set(currentTabId, inputValueRef.current);
    }
    if (old) doCloseTab(old.id, old.sessionId, false);
    setReadOnlyHiveSid(readOnly ? sid : null);    // only once the switch is not refused
    const tab = addHiveTab(sid, title, selectedAgentId || 'default');
    if (!tab) return;
    initTabState(tab.id, []);
    // This handler sets the new tab's React state itself: the sync-active-tab effect
    // skips this switch.
    tabSelectHandledRef.current = true;
    selectTab(tab.id);
    setSessionId(sid);
    setMessages([]);
    setPendingQuestion(null);
    setPendingPermissionRequestId(null);
    setContextWarning(null);
    setIsExpanded(false);
    setInputValue('');
    void loadSessionMessages(sid);
    startHiveRelay(tab.id, sid);
  }, [tabMapRef, activeTabIdRef, handleTabSelect, heldByDraft, updateTabState, messagesRef,
      sessionIdRef, doCloseTab, addHiveTab, selectedAgentId, initTabState,
      selectTab, setSessionId, setMessages, setPendingQuestion, setPendingPermissionRequestId, setContextWarning,
      setIsExpanded, loadSessionMessages, startHiveRelay]);
  // ... at the right of its run's page (SwarmOutDashboard follows the session). Another run's
  // page that holds words not sent asks first, unless a draft keeps the session there anyway.
  const openHiveSession = useCallback((sid: string, title: string, readOnly = false) => {
    if (!heldByDraft(sid)) leaveForSession(sid, () => showHiveSession(sid, title, readOnly));
  }, [heldByDraft, showHiveSession]);

  // A restarted daemon has no relay: the Hive tab would get the local hub's resync and
  // then nothing. Start it again on recovery (idempotent on the Host).
  useEffect(() => {
    const onRecovered = () => {
      const hive = hiveTabOf(tabMapRef.current.values());
      if (hive?.sessionId) startHiveRelay(hive.id, hive.sessionId);
    };
    window.addEventListener('swarm:backend-recovered', onRecovered);
    return () => window.removeEventListener('swarm:backend-recovered', onRecovered);
  }, [tabMapRef, startHiveRelay]);

  // Publish ChatPage's tab-owned closures + agent scope to the OverlayHost bridge
  // (decision B): dispatch/resume/delete are ChatPage responsibilities (it owns the
  // tab store); host-rendered surfaces (NewBrain, All Chats, the 4 workbench) reach them
  // via ctx. A ref-backed bridge (not context) so this does not re-render the host on
  // ChatPage updates. All Chats self-fetches its reactive session DATA off `agentId`.
  useEffect(() => {
    setOverlayCtxBridge({
      dispatchPrompt: handleDispatchJobPrompt,
      dispatchTodo: (todo) => handleDispatchTodo(todo as ToDo),
      dispatchTodoToTab: (todo) => handleDispatchTodoToTab(todo as ToDo),
      resumeSession: (s) => handleResumeSession(s as ChatSession),
      deleteSession: (s) => startDeleteSession(s as ChatSession),
      openHiveSession,
      // the list, whatever page was open there
      showSwarmOut: () => { goSwarmOut('run'); },
      showDispatchChat: () => { showDispatchChatRef.current(); },
    });
  }, [handleDispatchJobPrompt, handleDispatchTodo, handleDispatchTodoToTab, handleResumeSession, openHiveSession, handleTabSelect, startDeleteSession]);

  // agentId is published REACTIVELY through OverlayContext (not the non-reactive ref
  // bridge): an OPEN All Chats page must re-render its ['chatSessions', agentId] query
  // when the agent switches while open (e.g. the delete-agent fallback effect fires with
  // All Chats open). The context re-renders OverlayHost; the ref
  // bridge (host reads at render time) would leave it stale.
  useEffect(() => {
    setOverlayAgentId(selectedAgentId);
  }, [selectedAgentId, setOverlayAgentId]);

  // Handle delete session. The delete itself (deleteSessionNowRef, also the last step of a
  // delete whose runs were handed over) rejects when it fails, a refusal for open runs
  // included; the plain confirm then brings the runs dialog (a run sent meanwhile).
  deleteSessionNowRef.current = async (id: string) => {
    await chatService.deleteSession(id);
    forgetChat(queryClient, id);
    forgetCanvasComments(id);
    refetchSessions();
    if (sessionId === id) {
      handleNewChat();
    }
  };
  const handleDeleteSession = async (session: ChatSession) => {
    setDeleteConfirmSession(null);
    try {
      await deleteSessionNowRef.current(session.id);
    } catch (error) {
      // a run sent meanwhile: the backend refused; the runs dialog shows it (or says it
      // cannot list them)
      const refusal = await loadCloseWork().then((m) => m.isOpenRunsRefusal(error), () => false);
      if (refusal) {
        startDeleteSession(session, true);
        return;
      }
      console.error('Failed to delete session:', error);
      document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message: t('chat.closeTab.actionFailed',
        'That did not work. The tab or session is unchanged; try again.') } }));
    }
  };

  // Scrolling lives in each tab's own TabView (pages/chat/scrollFocus.ts):
  // landing on activation, following the live work, holding what the user reads.
  // ChatPage does not scroll.
  /** Flag to skip redundant sync-active-tab effect after handleTabSelect. */
  const tabSelectHandledRef = useRef(false);

  // Time-to-interactive logging (dev only)
  useEffect(() => {
    if (messagesReady && mountTimeRef.current) {
      if (import.meta.env.DEV) {
        console.log(`[ChatPage] Time to interactive: ${(performance.now() - mountTimeRef.current).toFixed(0)}ms`);
      }
      mountTimeRef.current = 0; // Only log once
    }
  }, [messagesReady]);

  // Register the initial/default tab in the per-tab state map on mount.
  // Without this, the first tab has no entry in tabMapRef and all
  // per-tab features (message tracking, abort isolation, status) are broken.
  useEffect(() => {
    if (activeTabId && !tabMapRef.current.has(activeTabId)) {
      initTabState(activeTabId, messages.length > 0 ? messages : []);
    }
  }, [activeTabId]);

  /**
   * File-based tab restore: load tab state from ~/.swarm-ai/open_tabs.json
   * via the backend API. Replaces the old localStorage/DB fallback approach.
   *
   * On success, the exact tabs the user had open are restored with their
   * sessionIds. The sync-active-tab effect then loads messages from the DB.
   *
   * On failure (file missing = fresh install), keeps the default tab.
   * Retries up to 3 times with 500ms delay if the backend isn't ready yet.
   */
  useEffect(() => {
    let mounted = true;

    const doRestore = async () => {
      setIsLoadingHistory(true);

      // Retry loop: backend daemon may not be ready on first mount.
      // Try up to 5 times with 500ms delay between attempts.
      let restored = false;
      for (let attempt = 0; attempt < 5 && !restored && mounted; attempt++) {
        if (attempt > 0) {
          await new Promise(r => setTimeout(r, 500));
          if (!mounted) return;
        }
        try {
          restored = await restoreFromFile();
        } catch (err) {
          console.warn(`[ChatPage] Tab restore attempt ${attempt + 1} failed:`, err);
        }
      }

      if (!mounted) return;
      tabsPlacedRef.current = true;

      if (restored) {
        console.log('[ChatPage] Tabs restored from open_tabs.json');
        // A restored Hive tab (already registered remote by the restore) gets its relay.
        const restoredHive = hiveTabOf(tabMapRef.current.values());
        if (restoredHive?.sessionId) startHiveRelayRef.current(restoredHive.id, restoredHive.sessionId);
        const activeId = activeTabIdRef.current;
        const activeState = activeId ? tabMapRef.current.get(activeId) : null;
        if (activeState?.sessionId) {
          try {
            await loadSessionMessages(activeState.sessionId);
            // Task 3 fix: force a visible repaint after messages load.
            // React 18 batching may hold the render until interaction;
            // breaking out via setTimeout ensures the paint fires immediately.
            if (mounted) {
              setTimeout(() => bumpStreamingDerivation(), 0);
            }
          } catch {
            // Session may no longer exist — reset to fresh tab
            if (mounted) {
              setMessages([]);
              setSessionId(undefined);
              setIsLoadingHistory(false);
              setMessagesReady(true);
            }
          }
        } else {
          // No session to load — show welcome screen
          if (mounted) {
            setMessages([]);
            setSessionId(undefined);
            setIsLoadingHistory(false);
            setMessagesReady(true);
          }
        }

        // Task 2 fix: preload messages for non-active restored tabs.
        // Routes through MessageStore.reconcile() which respects streaming
        // phase gate — if a tab starts streaming before preload resolves,
        // reconcile queues the data for post-stream flush instead of overwriting.
        if (mounted) {
          const preloadPromises: Promise<void>[] = [];
          for (const [tabId, tab] of tabMapRef.current.entries()) {
            if (tabId === activeId) continue;  // already loaded above
            if (!tab.sessionId) continue;       // new tab, no session
            if (tab.messages.length > 0) continue; // already has messages
            const sid = tab.sessionId;
            preloadPromises.push(
              chatService.getSessionMessagesPage(sid, INITIAL_TURNS)
                .then(({ messages: msgs, hasMore }) => {
                  hasMoreByTabRef.current.set(tabId, hasMore);
                  if (!mounted) return;
                  const tabRef = tabMapRef.current.get(tabId);
                  if (tabRef && tabRef.sessionId === sid) {
                    // Phase-gated via store: reconcile() is NO-OP during streaming,
                    // queues a thunk for execution on endStreaming().
                    const store = messageStoreRegistry.getOrCreate(tabId, { sessionId: sid });
                    store.reconcile(msgs);
                    // Only sync back if reconcile actually executed (not queued).
                    // During streaming, store.messages may not reflect the reconcile
                    // result — the deferred thunk will update after endStreaming().
                    if (store.phase === 'idle') {
                      tabRef.messages = store.messages;
                    }
                  }
                })
                .catch(err => {
                  console.warn(`[ChatPage] Background preload failed for tab ${tabId}:`, err);
                })
            );
          }
          // Fire all in parallel — don't block the UI
          if (preloadPromises.length > 0) {
            Promise.all(preloadPromises).then(() => {
              console.log(`[ChatPage] Background preloaded ${preloadPromises.length} tab(s)`);
            });
          }
        }
      } else {
        console.log('[ChatPage] No saved tabs found, using default tab');
        if (mounted) {
          setIsLoadingHistory(false);
          setMessagesReady(true);
        }
      }
      // the tabs are what they will be: the Swarm Out tab may now take a session the
      // backend started for it (an adoption before this would make the restore skip)
      tabsRestoredRef.current = true;
    };

    doRestore();
    return () => { mounted = false; };
  }, []);

  // ── Dynamic tab limit polling (Req 5.1, 6.4) ────────────────────────
  // Fetch max tabs on mount and poll every 30 seconds for memory pressure.
  // The fetched value updates maxTabsInfo (used for "+" button disabled state
  // and memory pressure indicator). Polling stops on unmount.
  useEffect(() => {
    // Initial fetch on mount
    fetchMaxTabs();

    const interval = setInterval(() => {
      fetchMaxTabs();
    }, 30_000);

    return () => clearInterval(interval);
  }, [fetchMaxTabs]);

  // Initialize with default agent — validate the selected agent exists in the DB.
  // Since selectedAgentId defaults to 'default' (the built-in SwarmAgent),
  // this effect only needs to handle the edge case where the agent was deleted.
  useEffect(() => {
    if (!selectedAgentId) return;
    // If agents list is loaded and our selected agent exists, nothing to do
    if (agents.length > 0) {
      const existingAgent = agents.find((a) => a.id === selectedAgentId);
      if (existingAgent) return;
    }
    // Agents not loaded yet or selected agent not found — fetch default
    setAgentLoadError(null);
    agentsService.getDefault().then(defaultAgent => {
      if (defaultAgent.id !== selectedAgentId) {
        setSelectedAgentId(defaultAgent.id);
      }
    }).catch(error => {
      console.error('Failed to fetch default agent:', error);
      setAgentLoadError(t('chat.defaultAgentError', 'Could not load Swarm. Restart SwarmAI and try again.'));
    });
  }, [agents, selectedAgentId, t]);

  // Refetch sessions when conversation completes
  useEffect(() => {
    if (sessionId && !isStreaming) {
      refetchSessions();
    }
  }, [sessionId, isStreaming, refetchSessions]);

  // (The persistent critical-context toast is a projection of the ACTIVE tab's
  //  level, owned by the stream hook — contextUsage.criticalToastAction — raised
  //  once per critical episode, dismissed whenever the active tab is not critical.)

  // Context usage is BACKEND-owned: re-read the backend snapshot when the active
  // tab or its session changes, when its turn ends, and on window focus.
  // Fire-and-forget — never blocks render.
  useContextUsageRefresh(activeTabId, sessionId, isStreaming, refreshContextUsage);

  // (CLI-native autocompact notice is a PERSISTENT in-stream system message appended
  //  to the tab's MessageStore by the stream hook's context_compacted branch — same
  //  path for active + background tab. No toast, no React-state slot, no switch-back
  //  restore, so no shared-slot race.)

  // Push session metadata to TopBar via LayoutContext (pure reads, no new API calls).
  // Use primitive deps only to avoid re-firing on every render (selectedAgent is
  // a new object ref each time). The cleanup sets null on unmount so the TopBar
  // falls back to the "SwarmAI" placeholder when ChatPage is not mounted.
  // Note: React runs old-cleanup → new-effect synchronously in the commit phase,
  // so the intermediate null is never painted.
  const activeTabTitle = openTabs.find(t => t.id === activeTabId)?.title;
  const agentName = selectedAgent?.name;
  /** The side of Swarm Out a link to one of its views lands on: a run's session is left by the
   *  dashboard (it hears of the link first), once the person agreed to leave what the page
   *  holds; until then the session is the side that is shown. */
  const swarmOutSide = useCallback(() => {
    if (isHiveTab(activeTabIdRef.current)) return activeTabIdRef.current!;
    return readRunPage().asking && tabMapRef.current.has(lastRightRef.current) ? lastRightRef.current : SWARM_OUT_TAB_ID;
  }, [activeTabIdRef, tabMapRef]);
  // ── Swarm Out: a new session only when the person asks (its welcome / new-session
  // design ③④). Nothing else changes this tab's session: not a tab switch, not a timer.
  // Hives live in the Swarm Out tab's settings view (the left-nav Hive page is gone):
  // a link anywhere to it switches to the tab (the dashboard opens the view)
  useEffect(() => {
    const go = () => { void handleTabSelect(swarmOutSide()); };
    window.addEventListener(OPEN_SWARM_OUT_SETTINGS, go);
    return () => window.removeEventListener(OPEN_SWARM_OUT_SETTINGS, go);
  }, [handleTabSelect, swarmOutSide]);
  const handleResumeSessionRef = useRef(handleResumeSession);
  handleResumeSessionRef.current = handleResumeSession;
  const swarmOutActive = activeTabId === SWARM_OUT_TAB_ID;
  // The shell's two ways into the main area (stores/mainPlaceStore): the Swarm key goes to
  // the person's chats (from Swarm Out: the chat they left), the Swarm Out key to its tab.
  const onSwarmOut = swarmOutActive || isHiveTab(activeTabId);
  const lastChatRef = useRef<string | null>(null);
  if (activeTabId && !onSwarmOut) lastChatRef.current = activeTabId;
  // ...and back to what was at its right: the dispatch chat, or a run's session
  const lastRightRef = useRef<string>(SWARM_OUT_TAB_ID);
  if (activeTabId && onSwarmOut) lastRightRef.current = activeTabId;
  useEffect(() => {
    const toChats = () => {
      const now = activeTabIdRef.current;
      if (now && !isSwarmOutTab(now) && !isHiveTab(now)) return;
      const chats = normalTabs(openTabsRef.current);
      const to = chats.find((x) => x.id === lastChatRef.current) ?? chats[0];
      if (to) void handleTabSelect(to.id); else handleNewSession();
    };
    const toSwarmOut = (e: Event) => {
      if ((e as CustomEvent<{ view?: string } | null>).detail?.view) { void handleTabSelect(swarmOutSide()); return; }
      // coming back from a chat, or from a page over it: as it was left. Pressed again: the
      // dispatch chat
      const away = !!activeOverlayRef.current || normalTabs([{ id: activeTabIdRef.current ?? '' }]).length > 0;
      const back = away && tabMapRef.current.has(lastRightRef.current);
      void handleTabSelect(back ? lastRightRef.current : SWARM_OUT_TAB_ID);
    };
    window.addEventListener(GO_CHATS_EVENT, toChats);
    window.addEventListener(GO_SWARM_OUT_EVENT, toSwarmOut);
    return () => {
      window.removeEventListener(GO_CHATS_EVENT, toChats);
      window.removeEventListener(GO_SWARM_OUT_EVENT, toSwarmOut);
    };
  }, [activeTabIdRef, tabMapRef, handleTabSelect, handleNewSession, swarmOutSide]);

  // ── The right side of Swarm Out: the dispatch chat, a run's Hive session, or a file ──
  const runPageId = useRunPage().open?.id ?? null;
  const runPageOpen = runPageId !== null;
  // a file opened from a run's page while its session was at the right: the session waits
  // behind it, and comes back when the file closes
  const [behindFile, setBehindFile] = useState<string | null>(null);
  const behindFileRef = useRef(behindFile);
  behindFileRef.current = behindFile;
  // Whichever way the dispatch chat came back, the session it took the place of is left: its
  // tab closes and its relay ends. One that holds a draft is kept, and so is one behind a file.
  useEffect(() => {
    if (activeTabId !== SWARM_OUT_TAB_ID) return;
    const hive = hiveTabOf(tabMapRef.current.values());
    if (!hive || behindFile === hive.id) return;
    if (hiveOver(hive.sessionId) || (!tabHasDraft(hive.id) && !hive.attachments.length)) closeHiveTab(hive.id);
  }, [activeTabId, behindFile, tabMapRef, tabHasDraft, hiveOver, closeHiveTab]);
  // it waits for the page it belongs to, a look at a chat between: once that shows another run,
  // or none, it is left
  const behindPage = useRef(runPageId);
  useEffect(() => {
    if (isHiveTab(activeTabId) || behindPage.current !== runPageId) setBehindFile(null);
    behindPage.current = runPageId;
  }, [activeTabId, runPageId]);
  const canvasBeside = canvas.isOpen && !canvas.collapse.railed;
  // beside a run's page the Canvas takes the chat's place: folded, it stays mounted (its draft,
  // its turn and its scroll with it), and the person can bring it back
  const [chatUnfolded, setChatUnfolded] = useState(false);
  const chatPanelRef = useRef<HTMLDivElement>(null);
  const chatFolded = swarmOutActive && runPageOpen && canvasBeside && !chatUnfolded;
  // the person asked for the chat itself: it is not folded by the switch that brings it
  const wantChat = useRef(false);
  const wasBeside = useRef({ tab: activeTabId, beside: canvasBeside });
  useLayoutEffect(() => {
    const was = wasBeside.current;
    if (was.tab === activeTabId && was.beside === canvasBeside) return;
    wasBeside.current = { tab: activeTabId, beside: canvasBeside };
    if (activeTabId !== SWARM_OUT_TAB_ID) return;
    // a Canvas that opens by itself never folds the chat the person is typing in
    const wanted = wantChat.current;
    wantChat.current = false;
    if (canvasBeside) setChatUnfolded(wanted || (was.tab === activeTabId && !!chatPanelRef.current?.contains(document.activeElement)));
    else if (was.tab === activeTabId && behindFileRef.current && tabMapRef.current.has(behindFileRef.current)) void handleTabSelect(behindFileRef.current);
  }, [activeTabId, canvasBeside, tabMapRef, handleTabSelect]);
  /** What the person brought to the right gets the focus: the message box, or the strip. */
  const focusRight = useCallback((what: 'box' | 'strip') => requestAnimationFrame(() => {
    const box = document.querySelector<HTMLElement>('[data-testid="chat-input"]');
    if (what === 'strip') document.querySelector<HTMLElement>('[data-testid="run-chat-strip"]')?.focus();
    else (box ?? chatPanelRef.current?.querySelector<HTMLElement>('button'))?.focus();
  }), []);
  const fileAskedRef = useRef(0);
  const showDispatchChatRef = useRef(() => {});
  showDispatchChatRef.current = () => {
    wantChat.current = !swarmOutActive;
    setChatUnfolded(true);
    setBehindFile(null);
    void handleTabSelect(SWARM_OUT_TAB_ID);
    focusRight('box');
  };
  const runSession = useMemo<RunSession>(() => ({
    sid: activeHiveSid,
    holdsDraft: () => activeTabHasDraft() && !hiveOver(activeHiveSid ?? undefined),
    // what the person looks at now stays: a command answered late may close the page meanwhile
    leave: () => {
      const hive = hiveTabOf(tabMapRef.current.values());
      if (isHiveTab(activeTabIdRef.current)) void handleTabSelect(SWARM_OUT_TAB_ID);
      else if (hive && (hiveOver(hive.sessionId) || (!tabHasDraft(hive.id) && !hive.attachments.length))) closeHiveTab(hive.id);
    },
    showFile: (detail) => {
      const from = activeTabIdRef.current;
      const open = () => document.dispatchEvent(new CustomEvent('swarm:open-file', { detail: { ...detail, tabId: SWARM_OUT_TAB_ID } }));
      // the session gives its place to a file that opens, never to one that cannot: the open
      // itself says why (useCanvasHost)
      const mine = ++fileAskedRef.current;
      void api.get('/workspace/file/resolve', { params: { path: detail.path } }).then(() => true, (err) => {
        const e = err as { statusCode?: number; response?: { status?: number } };
        return ![400, 404, 409].includes(e?.statusCode ?? e?.response?.status ?? 0);
      }).then((there) => {
        if (mine !== fileAskedRef.current || activeTabIdRef.current !== from) return;     // the last one asked for
        if (there) {
          setBehindFile(from);
          behindFileRef.current = from;
          void handleTabSelect(SWARM_OUT_TAB_ID);
        }
        open();
      });
    },
    closeFile: () => {
      if (!canvasBeside) return false;
      // edits not saved are the editor's to ask about
      if (canvas.fileDirty) document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message: t('ui.FileViewerPanel.unsavedChanges') } }));
      else canvas.close();
      return true;
    },
  }), [activeHiveSid, activeTabHasDraft, tabHasDraft, hiveOver, closeHiveTab, handleTabSelect, activeTabIdRef, tabMapRef, canvasBeside, canvas.fileDirty, canvas.close, t]);
  const swarmOutBlock = swarmOutActive
    ? newSessionBlock({ isStreaming: isStreaming || isSending, pendingQuestion, pendingPermissionRequestId })
    : null;
  const swarmOutLong = swarmOutActive && (contextWarning?.level === 'warn' || contextWarning?.level === 'critical');
  const startSwarmOutFresh = useCallback(() => {
    startSwarmOutFreshImpl({
      getTab: () => tabMapRef.current.get(SWARM_OUT_TAB_ID),
      liveBlock: swarmOutBlock,
      reset: resetTabToNewSession,
      clearContext: () => {
        updateTabState(SWARM_OUT_TAB_ID, { contextWarning: null });
        if (activeTabIdRef.current === SWARM_OUT_TAB_ID) setContextWarning(null);
      },
      // through the ref: the notice's action runs up to 15 s later, against the state
      // of then (a question may have arrived in the new session meanwhile)
      openOld: (sid) => {
        void chatService.getSession(sid).then((s) => { if (s) handleResumeSessionRef.current(s); }).catch(() => {
          document.dispatchEvent(new CustomEvent('swarm:toast', { detail: { message: t('swarmOut.fresh.openOldFailed') } }));
        });
      },
      handOverLater: (sid) => { swarmOutHandoverRef.current = sid; },
      t: (k) => t(k),
    });
  }, [tabMapRef, swarmOutBlock, resetTabToNewSession, updateTabState, activeTabIdRef, setContextWarning, t]);
  // A long session: one notice per session, saying why a new one loses nothing.
  const swarmOutLongNoticed = useRef<Set<string>>(new Set());
  useEffect(() => {
    if (!swarmOutLong) return;
    noticeLongSession(tabMapRef.current.get(SWARM_OUT_TAB_ID), contextWarning?.level, contextWarning?.pct,
      swarmOutLongNoticed.current, (k, o) => t(k, o));
  }, [swarmOutLong, contextWarning?.level, contextWarning?.pct, tabMapRef, t]);

  const contextPct = contextWarning?.pct ?? null;
  const fileCount = attachments.length;
  useEffect(() => {
    setActiveSessionMeta({
      topic: activeTabTitle || t('chat.newSession'),
      contextPct,
      fileCount,
      agentName: agentName || 'SwarmAI',
      sessionId,
      tabId: activeTabId ?? undefined,
    });
    return () => setActiveSessionMeta(null);
  }, [activeTabTitle, contextPct, fileCount, agentName, sessionId, activeTabId, setActiveSessionMeta, t]);

  // Cmd+1-9 / Ctrl+1-9 keyboard shortcuts for tab switching.
  // Uses openTabsRef to avoid re-registering the listener on every tab change.
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key >= '1' && e.key <= '9') {
        e.preventDefault();
        const idx = parseInt(e.key) - 1;
        // Numbers follow the tab strip, which holds the user's tabs only (the pinned
        // Swarm Out tab sits apart, after the strip's "+").
        const tabs = normalTabs(openTabsRef.current);
        if (tabs[idx]) {
          handleTabSelect(tabs[idx].id);
        }
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [handleTabSelect]);

  // Validate tabs against sessions - filter out tabs referencing deleted sessions (Req 3.4)
  // Guard: skip during initial restore — sessions query may return stale data
  // before the full session list is loaded, causing valid tabs to be invalidated.
  useEffect(() => {
    if (sessions.length === 0) return;
    if (!messagesReady) return; // Don't invalidate tabs before restore completes
    
    const validSessionIds = new Set(sessions.map(s => s.id));
    removeInvalidTabs(validSessionIds);
  }, [sessions, messagesReady, removeInvalidTabs]);

  // Sync active tab content when activeTabId changes (for tab switching/closing)
  // IMPORTANT: Only react to activeTabId changes — NOT sessionId or openTabs changes.
  // sessionId changes during streaming (session_start event) must not trigger
  // a reload, or it will wipe in-progress messages.
  // openTabs changes (from render counter bumps) must not re-trigger this effect.
  //
  // RACE FIX: Skip during initial tab restore (isLoadingHistory=true) to prevent
  // the else branch from wiping messages before doRestore finishes loading them.
  // Without this guard, restoreFromFile() sets activeTabId (triggering this effect)
  // before loadSessionMessages completes, causing messages=[] → layout collapse.
  const prevActiveTabIdRef = useRef<string | null>(null);
  useEffect(() => {
    if (!activeTabId) return;
    // Skip if activeTabId hasn't actually changed
    if (prevActiveTabIdRef.current === activeTabId) return;
    prevActiveTabIdRef.current = activeTabId;

    // Skip if handleTabSelect already synced state for this tab switch.
    // Reset the flag for the next switch.
    if (tabSelectHandledRef.current) {
      tabSelectHandledRef.current = false;
      return;
    }

    // Guard: skip during initial restore — doRestore handles message loading
    // directly and will set messagesReady when done. Without this, the else
    // branch below fires before the tab map is fully populated, wiping messages.
    if (isLoadingHistory) return;

    // Read tab metadata from the map (stable, not from openTabs which triggers re-renders)
    const activeTabState = tabMapRef.current.get(activeTabId);
    if (!activeTabState) return;

    // FIX (P0 tab-switch streaming content loss):
    // If the tab already has messages in memory (from streaming or prior load),
    // sync directly from tabState — do NOT fetch from backend.
    // Backend fetch overwrites in-progress streaming content with stale data.
    if (activeTabState.messages.length > 0) {
      setMessages([...activeTabState.messages]);
      setSessionId(activeTabState.sessionId);
      setPendingQuestion(activeTabState.pendingQuestion ?? null);
      return;
    }

    // Tab has no in-memory messages — load from backend if it has a session
    if (activeTabState.sessionId && activeTabState.sessionId !== sessionId) {
      loadSessionMessages(activeTabState.sessionId);
    } else if (!activeTabState.sessionId) {
      // Tab has no session — reset to welcome.
      // This covers both: switching to a fresh tab while another tab had
      // a session, AND the auto-created tab after closing the last one.
      setMessages([]);
      setSessionId(undefined);
      setPendingQuestion(null);
    }
  }, [activeTabId, sessionId, isStreaming, isLoadingHistory, loadSessionMessages, tabMapRef, setMessages, setSessionId, setPendingQuestion]);


  // Backfill a ToDo dispatch record once its tab owns a session. Pure decision
  // in planDispatchBackfill; here we perform the effect (dispatch + prune ref).
  // Reused by BOTH the active-tab bind effect below AND the background-tab
  // onTabSessionBound callback (fired from session_start for any tab) — one
  // helper, no per-branch duplication. Keeps ToDo logic in ChatPage, out of the
  // streaming hot path (the hook only fires an opaque callback).
  const backfillDispatchForTab = useCallback((tabId: string, boundSessionId: string) => {
    // The Swarm Out tab's new session got its id: the runs the session before it answered
    // for move to it (New session loses nothing). Same two bind paths as the ToDo backfill.
    const handover = planSwarmOutHandover(swarmOutHandoverRef.current, tabId, boundSessionId);
    if (handover) {
      swarmOutHandoverRef.current = null;
      handOverSwarmOutRuns(handover.from, handover.to);
    }
    const plan = planDispatchBackfill(dispatchPendingRef.current, tabId, boundSessionId);
    if (!plan.toDispatch) return;
    // Idempotency guard: a session_start on the ACTIVE tab reaches this helper by
    // BOTH paths — the onTabSessionBound callback (background/any-tab) AND the
    // global-sessionId bind effect. Without a guard the same record could dispatch
    // twice (Gate-2 race). One dispatch per (tab,session) pair, whichever path wins.
    const key = `${tabId}::${boundSessionId}`;
    if (backfilledTabSessionsRef.current.has(key)) return;
    backfilledTabSessionsRef.current.add(key);
    void todosService.dispatch(plan.toDispatch.todoId, plan.toDispatch.tabLabel, boundSessionId)
      .catch(() => {/* non-fatal */});
    dispatchPendingRef.current = plan.remaining;
  }, []);
  backfillDispatchForTabRef.current = backfillDispatchForTab;

  // ── The Swarm Out tab takes the session the backend started for it (pages/chat/swarmHub,
  // backend core/swarm_hub): the backend sends Swarm's own Needs You items into the Swarm
  // Out session, and starts one when the tab has none. While the tab has no session (and
  // nothing streams or waits in it), it asks every HUB_POLL_MS, claims the waiting session
  // and binds to it, the same way a resumed session loads (handleResumeSession). Desktop
  // only: a Hive's web frontend has no Swarm Out routes.
  const swarmHubLiveRef = useRef({ isStreaming, pendingQuestion });
  swarmHubLiveRef.current = { isStreaming, pendingQuestion };
  const bindSwarmHub = useCallback((sid: string) => {
    updateTabSessionId(SWARM_OUT_TAB_ID, sid);
    setTabIsNew(SWARM_OUT_TAB_ID, false);
    if (activeTabIdRef.current === SWARM_OUT_TAB_ID) {
      setSessionId(sid);
      setMessages([]);
      setPendingQuestion(null);
      void loadSessionMessages(sid);
    }
    // the runs a session before it answered for, and a ToDo put into its input, follow it
    backfillDispatchForTab(SWARM_OUT_TAB_ID, sid);
  }, [updateTabSessionId, setTabIsNew, activeTabIdRef, setSessionId, setMessages, setPendingQuestion,
    loadSessionMessages, backfillDispatchForTab]);
  const bindSwarmHubRef = useRef(bindSwarmHub);
  bindSwarmHubRef.current = bindSwarmHub;
  useEffect(() => {
    if (!isDesktop()) return undefined;
    const look = () => {
      if (!tabsRestoredRef.current) return;
      void adoptSwarmHub({
        getTab: () => {
          const tab = tabMapRef.current.get(SWARM_OUT_TAB_ID);
          if (!tab || activeTabIdRef.current !== SWARM_OUT_TAB_ID) return tab;
          const live = swarmHubLiveRef.current;   // the active tab's own React state
          return { ...tab, isStreaming: tab.isStreaming || live.isStreaming,
            pendingQuestion: tab.pendingQuestion ?? live.pendingQuestion };
        },
        hub: () => swarmOutService.hub(),
        adopt: (sid) => swarmOutService.adoptHub(sid),
        bind: (sid) => bindSwarmHubRef.current(sid),
      });
    };
    const first = setTimeout(look, 3_000);
    const timer = setInterval(look, HUB_POLL_MS);
    return () => { clearTimeout(first); clearInterval(timer); };
  }, [tabMapRef, activeTabIdRef]);

  // Bind the global sessionId to the active tab when a session materializes FOR
  // that tab — and backfill any pending ToDo-dispatch record. UNIFIED GUARD
  // (run_3e0672d2 perpetual-thinking fix): both actions gate on
  // canBindSessionToActiveTab, which refuses to bind/act on a session already
  // owned by ANOTHER tab. Previously this stamped ANY ambient global sessionId
  // onto a session-less active tab — so opening a fresh tab (dispatch / "+ New
  // Session" / resume) WHILE the prior tab was still streaming made the fresh
  // empty tab inherit the streaming session → two tabs, one session → perpetual
  // "thinking" + queued sends. The real per-tab bind already happens at the
  // source (session_start writes tabState.sessionId; resume calls
  // updateTabSessionId), so this effect is a backstop that must NEVER claim a
  // foreign session. One chokepoint fixes every tab-open entrance at once.
  useEffect(() => {
    // Read the LIVE map (not the memoized openTabs projection, which can lag the
    // direct tabState.sessionId writes session_start makes) so ownership is
    // decided against current truth.
    const liveTabs = [...tabMapRef.current.values()].map((t) => ({ id: t.id, sessionId: t.sessionId }));
    if (!canBindSessionToActiveTab(sessionId, activeTabId ?? undefined, liveTabs)) return;
    const boundSessionId = sessionId as string;
    const boundTabId = activeTabId as string;
    // Read from the map directly (stable, avoids openTabs dependency)
    const tabState = tabMapRef.current.get(boundTabId);
    if (tabState && !tabState.sessionId) {
      updateTabSessionId(boundTabId, boundSessionId);
    }
    // ToDo Dispatch backfill: this tab's session just materialized (active path).
    // Same helper the background-tab onTabSessionBound callback uses (unified).
    backfillDispatchForTab(boundTabId, boundSessionId);
    // `openTabs` in deps (not just consumed) makes this SELF-HEALING: if the guard
    // early-returned because another tab transiently owned this session, closing
    // or rebinding that tab changes the memoized openTabs identity → the effect
    // re-evaluates and completes the now-unblocked bind. Without it the effect
    // only re-runs on sessionId/activeTabId change and a transient block could
    // (in an unreached-but-possible ordering) strand the bind.
  }, [sessionId, activeTabId, updateTabSessionId, tabMapRef, openTabs, backfillDispatchForTab]);

  // Build content array from text and attachments using delivery strategy
  const buildContentArray = useCallback(
    async (text: string, fileAttachments: typeof attachments): Promise<ContentBlock[]> => {
      const content: ContentBlock[] = [];

      if (text.trim()) {
        content.push({ type: 'text', text } as ContentBlock);
      }

      for (const att of fileAttachments) {
        if (att.error || att.isLoading) continue;

        switch (att.deliveryStrategy) {
          case 'base64_image': {
            // Claude API image blocks only accept jpeg/png/gif/webp.
            // Guard: reject unsupported image types (should not reach here after
            // determineDeliveryStrategy fix, but defend in depth).
            const imgMime = (att.mediaType || '').trim().toLowerCase();
            if (imgMime && !CLAUDE_NATIVE_IMAGE_MIMES.has(imgMime)) {
              content.push({
                type: 'text',
                text: `[Attached image: ${att.name}] — ${imgMime} is not supported for native image processing. Use the Read tool to access this file.`,
              } as ContentBlock);
              break;
            }
            content.push({
              type: 'image',
              source: { type: 'base64', media_type: att.mediaType, data: att.base64! },
              _filename: att.name,
            } as unknown as ContentBlock);
            break;
          }
          case 'base64_document':
            // Claude API document blocks ONLY accept application/pdf.
            // Guard: reject non-PDF media types (should not reach here after
            // determineDeliveryStrategy fix, but defend in depth).
            if (att.mediaType && att.mediaType !== 'application/pdf') {
              content.push({
                type: 'text',
                text: `[Attached file: ${att.name}] — non-PDF document cannot be sent as base64. Use the Read tool to access this file.`,
              } as ContentBlock);
              break;
            }
            content.push({
              type: 'document',
              source: { type: 'base64', media_type: 'application/pdf', data: att.base64! },
              _filename: att.name,
            } as unknown as ContentBlock);
            break;
          case 'inline_text': {
            // Workspace files: read content at send time (fresh read)
            // File Picker files: textContent was set at attach time
            let textContent = att.textContent;
            if (!textContent && att.workspacePath && selectedAgentId) {
              try {
                const raw = await workspaceService.readFile(selectedAgentId, att.workspacePath);
                // Only use inline text if the file is UTF-8 text
                if (raw.encoding === 'utf-8') {
                  textContent = raw.content;
                } else {
                  // Binary file — fall back to path hint
                  content.push({
                    type: 'text',
                    text: `[Attached file: ${att.name}] saved at ${att.workspacePath} - use Read tool to access`,
                  } as ContentBlock);
                  continue;
                }
              } catch (err) {
                console.error(`Failed to read workspace file: ${att.name}`, err);
                content.push({ type: 'text', text: `[Failed to read file: ${att.name}]` } as ContentBlock);
                continue;
              }
            }
            content.push({
              type: 'text',
              text: `--- File: ${att.name} ---\n${textContent}\n--- End: ${att.name} ---`,
            } as ContentBlock);
            break;
          }
          case 'path_hint':
            if (att.workspacePath) {
              // Workspace Explorer drag — file already on disk, just reference it
              content.push({
                type: 'text',
                text: `[Attached file: ${att.name}] saved at ${att.workspacePath} - use Read tool to access`,
              } as ContentBlock);
            } else if (att.base64) {
              // File Picker: all path_hint files (binary docs, large text, audio, video).
              // Send as a document block so the backend can save to Attachments/
              // and generate a smart path hint with file-type-specific guidance.
              content.push({
                type: 'document',
                source: { type: 'base64', media_type: att.mediaType || 'application/octet-stream', data: att.base64 },
                _filename: att.name,
              } as unknown as ContentBlock);
            } else {
              // Fallback: mention the file by name so agent knows it was attached
              content.push({
                type: 'text',
                text: `[Attached ${att.type} file: ${att.name} (${(att.size / (1024 * 1024)).toFixed(1)}MB) — file was attached from system file picker]`,
              } as ContentBlock);
            }
            break;
          case 'terminal_context':
            // Not a content block: rides the request's terminalContext (fenced
            // UNTRUSTED data on the backend) — terminalContextOf at each send site.
            break;
        }
      }

      // A message that is ONLY terminal output still needs a user-turn body.
      if (content.length === 0 && fileAttachments.some((a) => a.deliveryStrategy === 'terminal_context' && !a.error)) {
        content.push({ type: 'text', text: '[Attached terminal output]' } as ContentBlock);
      }

      return content;
    },
    [selectedAgentId]
  );

  /** What is in a tab's composer now, and the one place that puts something into it
   *  (absent = leave that part alone), whether or not the tab is the active one. */
  const draftOf = useCallback((tabId: string) => ({
    text: activeTabIdRef.current === tabId ? inputValueRef.current : (inputValueMapRef.current.get(tabId) ?? ''),
    attachments: tabMapRef.current.get(tabId)?.attachments ?? [],
  }), [tabMapRef, activeTabIdRef]);
  const writeDraft = useCallback((tabId: string, draft: { text?: string; attachments?: UnifiedAttachment[] }) => {
    const tab = tabMapRef.current.get(tabId);
    if (!tab) return;
    const active = activeTabIdRef.current === tabId;
    if (draft.text !== undefined) {
      if (active) {
        inputValueRef.current = draft.text;   // a second write before the next render builds on it
        setInputValue(draft.text);
      }
      else inputValueMapRef.current.set(tabId, draft.text);
    }
    if (draft.attachments) {
      if (active) restoreAttachments(draft.attachments);
      else tab.attachments = draft.attachments;
    }
  }, [tabMapRef, activeTabIdRef, setInputValue, restoreAttachments]);

  /** Give a draft back to the tab it was taken from (a send that did not happen):
   *  into that tab's composer, never another tab's, and never over what the user
   *  has typed or attached there since. */
  const restoreDraft = useCallback((tabId: string, text: string, atts: UnifiedAttachment[]) => {
    if (tabMapRef.current.has(tabId)) writeDraft(tabId, draftToRestore(draftOf(tabId), { text, attachments: atts }));
  }, [tabMapRef, draftOf, writeDraft]);

  // Send / stop / continue live in pages/chat/turnControls (A1, design
  // 2026-10-24-chat-stream-structure.md): built from this render's values and
  // read through a ref, so the handlers below keep a stable identity.
  const turnDepsRef = useRef<TurnControlDeps | null>(null);
  turnDepsRef.current = {
    tabs: () => tabMapRef.current,
    activeTabId: () => activeTabIdRef.current,
    agentId: () => selectedAgentId,
    options: () => ({ enableSkills, enableMCP }),
    composer: {
      text: () => inputValueRef.current,
      attachments: () => attachmentsRef.current,
      clear: () => { setInputValue(''); clearAttachments(); },
      clearText: () => setInputValue(''),
      restore: restoreDraft,
    },
    buildContent: buildContentArray,
    stores: messageStoreRegistry,
    chat: chatService,
    stream: {
      handler: createStreamHandler,
      error: createErrorHandler,
      complete: createCompleteHandler,
      disconnect: createDisconnectHandler,
      liveness: streamLivenessFor,
    },
    initTab: (tabId) => initTabState(tabId, messagesRef.current),
    setLocalSending: (on, tabId) => setLocalSending(on, tabId),
    incrementStreamGen,
    setTabStatus: updateTabStatus,
    titleFromFirstMessage: (tabId, text) => {
      const tab = openTabsRef.current.find((x) => x.id === tabId);
      if (!tab?.isNew) return;
      updateTabTitle(tabId, text.slice(0, 25) + (text.length > 25 ? '...' : ''));
      setTabIsNew(tabId, false);
    },
    updateTab: updateTabState,
    noteSend,
    editorContext: editorContextFor,
    rebindQueue,
    syncQueuedBadges,
    setMessages,
    clearPendingQuestion: () => setPendingQuestion(null),
    clearPendingPermission: () => setPendingPermissionRequestId(null),
    dismissNotice: (tabId, id) => tabNoticeStore.dismiss(tabId, id),
    permissionLoading: permissionLoadingTabs.current,
    newClientId,
  };

  // Handle send message (Req 7.1): stable identity, the latest deps via the ref
  const handleSendMessage = useCallback(async (clientId?: string) => {
    const deps = turnDepsRef.current!;
    await (clientId ? sendFollowed(deps, clientId) : sendMessage(deps));
  }, []);

  // Wire handleSendMessage ref for voice conversation mode (avoids circular dep)
  handleSendMessageRef.current = handleSendMessage;

  // Bridge the recovery_exhausted "Start fresh session" action. It resets the
  // tab the notice belongs to BY ID — the old select-then-clear-active order
  // could clear the wrong tab when the active tab changed in between.
  startFreshRef.current = (tabId: string) => {
    resetTabToNewSession(tabId);
  };

  /** Retry a "Not sent" message (pages/chat/retrySend): same request, same client_id. */
  const handleRetrySend = useCallback((tabId: string, messageId: string) => {
    const tab = tabMapRef.current.get(tabId);
    const store = messageStoreRegistry.get(tabId);
    if (!tab || !store || !selectedAgentId) return;
    const plan = retrySend(tab, store, messageId);
    if (!plan) return;
    tab.userStopped = false;
    tab.hasReceivedData = false;
    tab.isReconnecting = false;
    tab.reconnectionAttempt = 0;
    tab._pendingResendOnRecovery = false;
    tab._pendingResendAssistantId = undefined;
    incrementStreamGen();
    setLocalSending(true, tabId);
    updateTabStatus(tabId, 'streaming');
    const send = () => (setLocalSending(true, tabId), noteSend(tabId, plan.request), chatService.streamChat(
      { ...plan.request, sessionId: tabMapRef.current.get(tabId)?.sessionId ?? plan.request.sessionId, clientId: plan.request.clientId },
      createStreamHandler(plan.assistantId, tabId),
      createErrorHandler(plan.assistantId, tabId),
      createCompleteHandler(tabId),
      createDisconnectHandler(tabId),
      streamLivenessFor(tabId),
    ));
    const abort = send();
    tab.abortController = { abort: () => { abort(); }, signal: { aborted: false } } as unknown as AbortController;
    tab.retryStreamFn = send;
  }, [tabMapRef, selectedAgentId, incrementStreamGen, setLocalSending, updateTabStatus, noteSend, createStreamHandler, createErrorHandler, createCompleteHandler, createDisconnectHandler, streamLivenessFor]);

  /** Cancel a message the session has not read yet (pages/chat/cancelMessage). */
  const handleCancelQueued = useCallback((tabId: string, messageId: string) =>
    cancelMessage({
      tabs: tabMapRef.current,
      store: (id) => messageStoreRegistry.get(id),
      cancelPending: chatService.cancelPending,
      giveBack: (id, message) => writeDraft(id, draftWithCancelled(draftOf(id), message)),
      notice: (tab, sid, n) => tabNoticeStore.post(tab, sid, n),
      sync: syncQueuedBadges,
      t,
    }, tabId, messageId), [tabMapRef, draftOf, writeDraft, syncQueuedBadges, t]);

  // Handle answering AskUserQuestion (pages/chat/turnControls)
  const handleAnswerQuestion = (toolUseId: string, answers: Record<string, string>) =>
    answerQuestion(turnDepsRef.current!, toolUseId, answers);

  // Handle QUEUE_TIMEOUT retry — re-sends the saved message when user clicks Retry.
  // Reads the retryPayload that was stashed in tabState by useChatStreamingLifecycle
  // when the backend returned QUEUE_TIMEOUT with a retryPayload.
  const handleRetryQueueTimeout = useCallback(() => {
    const tabId = activeTabIdRef.current;
    if (!tabId) return;
    const tabState = tabMapRef.current.get(tabId);
    const retry = tabState?.queueTimeoutRetry;
    if (!retry || !selectedAgentId) return;

    // Clear the retry payload so button disappears
    if (tabState) tabState.queueTimeoutRetry = null;

    // Remove the error message from the chat (last message should be the error)
    setMessages((prev) => {
      const last = prev[prev.length - 1];
      if (last?.isError) return prev.slice(0, -1);
      return prev;
    });

    // Re-initiate the stream with the saved payload
    incrementStreamGen();
    setLocalSending(true, tabId);
    if (tabId) updateTabStatus(tabId, 'streaming');

    // The SAME send again: the server handed this message back with its client_id
    // (it could not keep it) and removed its row, so this resend runs once
    // (backend core/send_requests). A payload without one predates that.
    const clientId = retry.clientId ?? newClientId();
    // The handed-back message's own terminal output (backend _hand_back_send).
    const retryTerminal = retry.terminalContext?.bufferTail
      ? { bufferTail: retry.terminalContext.bufferTail, cwd: retry.terminalContext.cwd ?? '' }
      : undefined;
    const assistantMessageId = `${clientId}-asst`;
    const assistantPlaceholder: Message = { id: assistantMessageId, role: 'assistant', content: [], timestamp: new Date().toISOString() };
    // SINGLE-WRITER: clear the error from the store, then append the placeholder
    // so streaming deltas land (see insertOptimisticMessages).
    const retryStore = tabId ? messageStoreRegistry.getOrCreate(tabId) : null;
    if (retryStore) {
      retryStore.remove((m) => !!m.isError);
      retryStore.append(assistantPlaceholder);
    } else {
      setMessages((prev) => [...prev.filter(m => !m.isError), assistantPlaceholder]);
    }

    const timeoutRequest = noteSend(tabId, {
      agentId: retry.agentId ?? selectedAgentId,
      sessionId: retry.sessionId,
      ...(retry.content ? { content: retry.content as ContentBlock[] } : { message: retry.userMessage ?? '' }),
      enableSkills,
      enableMCP,
      clientId,
      ...(retryTerminal && { terminalContext: retryTerminal }),
    });
    const timeoutSend = () => (setLocalSending(true, tabId), noteSend(tabId, timeoutRequest), chatService.streamChat(
      { ...timeoutRequest, sessionId: tabMapRef.current.get(tabId)?.sessionId ?? timeoutRequest.sessionId },
      createStreamHandler(assistantMessageId, tabId),
      createErrorHandler(assistantMessageId, tabId),
      createCompleteHandler(tabId),
      createDisconnectHandler(tabId),
      streamLivenessFor(tabId),
    ));
    const abort = timeoutSend();

    // Store abort function; a reconnect re-sends THIS message
    updateTabState(tabId, {
      abortController: { abort: () => { abort(); }, signal: { aborted: false } } as unknown as AbortController,
      hasReceivedData: false,
      isReconnecting: false,
      reconnectionAttempt: 0,
      retryStreamFn: timeoutSend,
    });
  }, [selectedAgentId, enableSkills, enableMCP, incrementStreamGen, setLocalSending, setMessages, updateTabStatus, noteSend, createStreamHandler, createErrorHandler, createCompleteHandler, createDisconnectHandler, activeTabIdRef, tabMapRef]);

  // Handle escalation option click — sends the chosen option as a chat message.
  // Marks the escalation block as resolved optimistically, then sends.
  const handleEscalationSelect = useCallback((escalationId: string, optionLabel: string) => {
    // Optimistic UI: mark escalation as resolved — in the active tab's STORE
    // (the display source for the keep-mounted TabView) and the shared mirror.
    const escTabId = activeTabIdRef.current;
    const escStore = escTabId ? messageStoreRegistry.get(escTabId) : null;
    if (escStore) {
      const target = escStore.messages.find((m) =>
        m.content.some((b) => b.type === 'escalation' && (b as { id: string }).id === escalationId));
      if (target) {
        escStore.updateById(target.id, (msg) => ({
          ...msg,
          content: msg.content.map((block) =>
            block.type === 'escalation' && (block as { id: string }).id === escalationId
              ? { ...block, status: 'resolved', resolution: optionLabel }
              : block,
          ),
        }));
      }
    }
    setMessages((prev) => prev.map((msg) => ({
      ...msg,
      content: msg.content.map((block) =>
        block.type === 'escalation' && (block as { id: string }).id === escalationId
          ? { ...block, status: 'resolved', resolution: optionLabel }
          : block,
      ),
    })));
    // Send the choice as a user message (direct ref mutation, synchronous send)
    inputValueRef.current = optionLabel;
    handleSendMessage();
  }, [handleSendMessage, setMessages, activeTabIdRef]);

  // Handle Continue — sends "continue" as user message when model stopped prematurely.
  // Matches Claude Code terminal /continue behavior.
  // It is a send of its own: the text and files the person has in the composer for their
  // next message are neither sent nor touched.
  const handleContinue = useCallback(() => {
    void sendMessage(withComposerText(turnDepsRef.current!, 'continue'));
  }, []);

  // Handle inline permission decision — called from InlinePermissionRequest component
  // via ContentBlockRenderer → AssistantMessageView → MessageBubble prop chain.
  const handlePermissionDecision = (requestId: string, decision: 'approve' | 'deny', remember?: boolean) =>
    decidePermission(turnDepsRef.current!, requestId, decision, remember);

  // ── Stable callback identities for memoized MessageBubble ──────────────
  // handleAnswerQuestion and handlePermissionDecision are intentionally NOT
  // useCallback-wrapped (their bodies close over many values and live in a
  // regression-prone area). To let React.memo(MessageBubble) short-circuit
  // historical bubbles, we expose stable wrappers via the latest-ref pattern:
  // identity never changes, but each call invokes the freshest impl — zero
  // stale-closure risk and no dependency array to get wrong.
  const handleAnswerQuestionRef = useRef(handleAnswerQuestion);
  handleAnswerQuestionRef.current = handleAnswerQuestion;
  const stableHandleAnswerQuestion = useCallback(
    (toolUseId: string, answers: Record<string, string>) =>
      handleAnswerQuestionRef.current(toolUseId, answers),
    [],
  );

  const handlePermissionDecisionRef = useRef(handlePermissionDecision);
  handlePermissionDecisionRef.current = handlePermissionDecision;
  const stableHandlePermissionDecision = useCallback(
    (requestId: string, decision: 'approve' | 'deny', remember?: boolean) =>
      handlePermissionDecisionRef.current(requestId, decision, remember),
    [],
  );

  // Stop a tab's background agents while no turn runs (TabView's background line):
  // the same POST /chat/stop. Its receipt is persisted and reaches every tab on
  // the transcript feed (hooks/transcriptFeed), this one too.
  const handleStopBackgroundRef = useRef(async (_tabId: string) => false);
  handleStopBackgroundRef.current = (tabId: string) => stopBackground(turnDepsRef.current!, tabId);
  const stableStopBackground = useCallback((tabId: string) => handleStopBackgroundRef.current(tabId), []);

  // Handle stop (pages/chat/turnControls stopTurn): synchronous UI feedback, a
  // fire-and-forget backend stop, one Stop at a time per tab.
  const handleStop = () => stopTurn(turnDepsRef.current!);
  // An Agents panel's "Stop all" (chat turn spec v6 §3.2) is the Stop button: it stops
  // the active tab's turn, whose message holds the panel.
  const handleStopRef = useRef(handleStop);
  handleStopRef.current = handleStop;
  useEffect(() => {
    // "Stop all" from an Agents panel stops the turn — only when it came from the
    // session on screen (only the active tab's panel can be clicked, but a stray or
    // programmatic dispatch must never stop another session).
    const onStopTurn = (e: Event) => {
      const from = (e as CustomEvent<{ sessionId?: string }>).detail?.sessionId;
      if (from && from !== sessionIdRef.current) return;
      handleStopRef.current();
    };
    window.addEventListener(STOP_TURN_EVENT, onStopTurn);
    return () => window.removeEventListener(STOP_TURN_EVENT, onStopTurn);
  }, []);

  // --- Context Refresh (Same-Tab Restart) ---
  const handleRefreshContext = useCallback(async () => {
    if (!sessionId || isStreaming) return;
    // The tab + session this refresh is for, captured now: a failure must land
    // on this tab even if the user switches tabs while the request runs.
    const refreshTabId = activeTabIdRef.current;
    const refreshSessionId = refreshTabId ? tabMapRef.current.get(refreshTabId)?.sessionId : undefined;
    setIsRefreshing(true);
    try {
      await chatService.refreshSession(sessionId);
      // Append a system separator (refresh- prefix → NOT a resume boundary, so
      // it does not dim prior messages). Route through the MessageStore — a
      // setMessages-only write would be clobbered by the store→React sync.
      insertOptimisticMessages(refreshTabId, [
        {
          id: `refresh-${Date.now()}`,
          role: 'system' as const,
          content: [{ type: 'text' as const, text: 'Context refreshed' }],
          timestamp: new Date().toISOString(),
        },
      ]);
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : t('ui.ChatPage.refreshFailedPlain');
      tabNoticeStore.post(
        refreshTabId ? tabMapRef.current.get(refreshTabId) : undefined,
        refreshSessionId,
        {
          id: 'refresh-failed',
          severity: 'warning',
          message: msg.includes('active') ? t('ui.ChatPage.refreshBusy') : t('ui.ChatPage.refreshFailed', { msg }),
          autoDismissMs: 8000,
        },
      );
    } finally {
      setIsRefreshing(false);
      setShowRefreshModal(false);
    }
  }, [sessionId, isStreaming, insertOptimisticMessages, activeTabIdRef, tabMapRef]);


  // 🔔 Attention queue — polled ONCE here (single 30s poll). Feeds the Alerts
  // "Needs You" pill badge (count). 2026-08-08: unified backend authority
  // (GET /api/attention) via useAttentionQueue — replaces the old 3-source
  // frontend merge (paused+jobs+waiting-tabs); the waiting/streaming coupling is
  // GONE (Need You is decoupled from chat). Clicking the pill opens the fullscreen
  // needs-you overlay, which loads + dispatches items itself.
  const attentionCount = personCount(useAttentionQueue());

  // 🔔 Alerts pill lives in the LEFT SIDEBAR (run_2bdc68ad), not the tab row —
  // the attention signal is GLOBAL (cross-tab / paused runs / failing jobs), so
  // it belongs on the fixed-width left chrome, unaffected by Canvas open/close.
  // But useRadarAttention (+ its openTabs/currentSessionId dependency) and the
  // the hook (and selectTab) are OWNED here by ChatPage;
  // the sidebar (ThreeColumnLayout's LeftSidebar) is a SIBLING tree with no
  // access to them. So we keep the hook + callbacks here and createPortal the
  // pill INTO the sidebar's #sidebar-alerts-slot node. This keeps a SINGLE poll,
  // uses the LIVE callbacks (no closure-snapshot / stale-tab OT01 trap), and adds
  // zero new cross-tree event (Gate-1 verified: lifting the hook up would instead
  // require bridging tab-state INTO the sidebar — net more mechanism).
  const [alertsSlot, setAlertsSlot] = useState<HTMLElement | null>(null);
  useEffect(() => {
    // The slot is rendered by LeftSidebar, which renders BEFORE ChatPage in the
    // same ThreeColumnLayout pass, so this effect (post-commit) normally finds it
    // on the first synchronous try. The bounded rAF retries are belt-and-suspenders
    // for a ChatPage remount where the sidebar hasn't repainted yet — they close
    // the "portal silently renders nothing" tail (Gate-1 #2 + REVIEW Finding 2)
    // without an unbounded poll.
    let raf = 0;
    let tries = 0;
    const MAX_TRIES = 5;
    const resolve = () => {
      const el = document.getElementById('sidebar-alerts-slot');
      if (el) { setAlertsSlot(el); return; }
      if (tries++ < MAX_TRIES) raf = requestAnimationFrame(resolve);
    };
    resolve();
    return () => { if (raf) cancelAnimationFrame(raf); };
  }, []);

  // Every open tab's task state: the header's marks and the line above the input.
  const taskStates = useTaskStates(openTabs.map((tab) => tab.id), (id) => tabMapRef.current.get(id));
  // ...what the left nav, the light strand and All Chats show of them (stores/mainPlaceStore)...
  const chatKinds = normalTabs(openTabs).map((tab) => `${tab.id}:${taskStates[tab.id]?.state.kind ?? ''}:${tab.title}`);
  const strip = [activeTabId, ...chatKinds, ...Object.values(tabStatuses)].join('|');
  const chatsWorking = normalTabs(openTabs).some((tab) => taskStates[tab.id]?.state.kind === 'running');
  const swarmOutWaits = taskStates[SWARM_OUT_TAB_ID]?.state.kind === 'waits_for_you';
  const states = Object.values(taskStates).filter((s) => s.sessionId && (s.state.kind === 'running' || s.state.kind === 'waits_for_you'))
    .map((s) => `${s.sessionId}=${s.state.kind}`).join('\n');
  useEffect(() => {
    publishMainPlace({ at: onSwarmOut ? 'swarm-out' : 'chats', working: chatsWorking, swarmOutWaits, strip, states });
  }, [onSwarmOut, chatsWorking, swarmOutWaits, strip, states]);
  // ...and the system's notification when one changes while the person is in another app.
  useStateNotifications(taskStates, health.status);
  const hiveOff = isHiveTab(activeTabId) && offHive !== null && offHive.sid === sessionId ? offHive : null;
  const inputReadOnly = hiveOff !== null || (isHiveTab(activeTabId) && readOnlyHiveSid !== null && readOnlyHiveSid === sessionId);
  // in the conversation's place while a Hive session has none to show
  const hiveGap: SessionGap = hiveOff ? hiveOff.why : unreadHiveSid !== null && unreadHiveSid === sessionId ? 'unread' : 'none';
  const retryHive = useCallback(() => {
    if (!activeHiveSid || !activeTabIdRef.current) return;
    void loadSessionMessages(activeHiveSid);
    startHiveRelay(activeTabIdRef.current, activeHiveSid);
  }, [activeHiveSid, activeTabIdRef, loadSessionMessages, startHiveRelay]);
  const hiveEmpty = useMemo(() => <SessionEmpty sid={activeHiveSid} gap={hiveGap} onRetry={retryHive} />, [activeHiveSid, hiveGap, retryHive]);
  // what the folded dispatch chat's strip says, and the way back to it: a session that waits
  // behind the file is left then
  const dispatchState: StripState = swarmOutWaits ? 'waiting' : taskStates[SWARM_OUT_TAB_ID]?.state.kind === 'running' ? 'working' : 'idle';
  /** An accepted run says so even when its machine closed: nothing more is done to it. */
  const readOnlyLine = hiveOff && hiveOff.why !== 'ended' ? hiveOff.why : readOnlyHiveSid === sessionId ? 'readOnly' : 'ended';
  const inputDisabled = health.status === 'disconnected' || isLimited('/chat') || isWaitingForBusy || isRefreshing;

  // Render
  return (
    <ChatDropZone addFiles={addFiles} addWorkspaceFiles={addWorkspaceFiles}>
    <div className="flex-1 flex flex-col min-h-0">
      <ChatHeader
        page={placeOf(activeOverlay)}
        onPageHome={() => {
          const home = PLACES[placeOf(activeOverlay)!].home!;
          window.dispatchEvent(new CustomEvent(PAGE_HOME_EVENT));
          if (home !== activeOverlay) openOverlay(home);
        }}
        openTabs={openTabs}
        activeTabId={activeTabId}
        onTabSelect={handleTabSelect}
        onTabClose={handleTabClose}
        onNewSession={handleNewSession}
        tabStatuses={tabStatuses}
        taskStates={taskStates}
        isNewTabDisabled={normalTabs(openTabs).length >= normalChatMax(maxTabsInfo.chatMax)}
        outputCount={canvas.outputCount}
        lastSeenOutputCount={canvas.lastSeenOutputCount}
        canvasOpen={canvas.isOpen}
        onOpenCanvas={() => window.dispatchEvent(new CustomEvent('swarm:open-canvas'))}
      />

      {/* The sign-in problem line, in flow under the tab bar (design 2026-11-01-settings-
          account-merge §4.1); hidden while Settings is open, which shows the same state. */}
      <ErrorBoundary fallback={null}><CredentialBanner hidden={activeOverlay === 'settings'} /></ErrorBoundary>

      {/* 🔔 Alerts pill — portaled into the left-sidebar slot (run_2bdc68ad).
          Rendered here (not in the sidebar) so it uses ChatPage's live poll +
          callbacks directly; createPortal only relocates the DOM node, the pill
          stays a ChatPage child in the React tree (fresh props every render).
          Overlay-aware wrappers (meta-review): the sidebar (and thus this pill)
          stays clickable UNDER an open fullscreen domain overlay, whose scrim
          covers the chat area. So acting on an alert — injecting a prompt or
          switching tabs — must first return to chat (dispatch back-to-chat, which
          every overlay closes on), else the user acts but keeps seeing the overlay,
          not the result. Fires only when an overlay is actually open. */}
      {alertsSlot && createPortal(
        <AlertsPill count={attentionCount} onPrefetch={() => prefetchNav(queryClient, 'needs-you')} />,
        alertsSlot,
      )}

      {/* The content row under the bar, and an open page's positioning parent (OverlayHost).
          `data-page`: a page covers it, so what is behind is hidden (mounted all the same).
          `data-sheet`: a chat and its Canvas share one sheet, so they read as one session;
          Swarm Out keeps its dashboard, its chat and its Canvas apart. */}
      <div className="app-row" data-strand="row" data-page={activeOverlay ? '' : undefined}
        data-sheet={onSwarmOut ? undefined : ''}>
        {/* Delete Confirmation Dialog */}
        <ConfirmDialog
          isOpen={!!deleteConfirmSession}
          title={t('chat.deleteSession')}
          message={t('chat.deleteSessionConfirm')}
          confirmText={t('common.button.delete')}
          cancelText={t('common.button.cancel')}
          variant="danger"
          onConfirm={() => deleteConfirmSession && handleDeleteSession(deleteConfirmSession)}
          onClose={() => setDeleteConfirmSession(null)}
        />

        {/* R6b: the close of a tab that still works (pages/chat/closeTabWork) */}
        {closeAsk && (
          <Suspense fallback={null}>
            <CloseTabDialog
              ask={closeAsk}
              busy={closeBusy}
              onConfirm={() => { void confirmCloseTab(); }}
              onOpenSwarmOut={() => { if (!closeBusy) { endCloseAsk(); void handleTabSelect(SWARM_OUT_TAB_ID); } }}
              onCancel={() => { if (!closeBusy) endCloseAsk(); }}
            />
          </Suspense>
        )}

        {/* Swarm Out (pages/chat/swarmOut.ts): when its pinned tab is active, its
            dashboard takes the left of the row and the chat column below sits on its
            right at a width the user drags (SwarmOutChatResize). The chat column itself
            is the same one every tab uses, so the Swarm Out conversation is a real chat
            session. The dashboard must stay the column's previous sibling: the drag
            ceiling measures it there. */}
        {/* A run's Hive session is shown there too, in the same column: the dashboard then
            shows that run's page (swarm-out/run). */}
        {/* Kept mounted (hidden on other tabs) so its view choice survives a tab switch.
            Its own region boundary: a render error in the dashboard shows one error line
            where it was (only while Swarm Out is shown), never the app's Reload screen. */}
        <ErrorBoundary variant="region" hidden={!onSwarmOut}>
          <SwarmOutDashboard hidden={!onSwarmOut}
            onOpenSession={openHiveSession} session={runSession} />
        </ErrorBoundary>

        {/* Main Chat Area.
            `contain:layout` (run_26172836) SEVERS the layout coupling between this
            column and the Canvas (FileViewerPanel) — its sibling in the parent flex
            row above. Root fix for the recurring "Canvas 开着时 chat input 输入卡死":
            the chat textarea's autogrow (on older WebKit without field-sizing) writes
            style.height and reads scrollHeight, forcing a synchronous flush of the
            shared row that re-lays-out the large Canvas surface. Layout containment on
            THIS column (the reflow SOURCE) means its internal reflow can no longer
            propagate to the row/Canvas sibling — belt-and-suspenders with the
            field-sizing elimination in ChatInput (which removes the reflow entirely on
            modern WebKit). The prior fix contained the Canvas side (the amplifier); this
            contains the source side (Gate-1 finding). Safe: the column is flex-1 +
            overflow-hidden, so its size is imposed by the row, not by content — plain
            `contain:layout` (NOT size) needs no explicit dimensions.
            `chat-panel`: the chat-column container (index.css explains why it is safe). */}
        <div className="app-sheet chat-panel flex-1 flex flex-col min-w-0 overflow-hidden [contain:layout]" ref={chatPanelRef}
          // Swarm Out active: the column takes the user's width (default 560px, drag
          // its left edge to widen) beside its dashboard, never below 360px and never
          // so wide the dashboard drops under 420px (SwarmOutChatResize).
          style={chatFolded ? { display: 'none' } : onSwarmOut ? chatColumnStyle(swarmOutChat.width) : undefined}
          data-testid="chat-panel"
        >
          {onSwarmOut && swarmOutChat.seam}
          {/* Swarm Out's conversation is where work is sent out: it says so, with the one way
              to give it a new session */}
          {swarmOutActive && (
            <div className="flex h-11 flex-none items-center gap-2 pl-5 pr-3.5 text-body font-semibold" data-testid="swarm-out-chat-head">
              <span className="material-symbols-outlined icon-sm text-[var(--color-zone-work)]" aria-hidden>send</span>
              {t('swarmOut.chatTitle')}
              <span className="ml-auto flex items-center gap-1">
                {runPageOpen && canvasBeside && (
                  <button type="button" className="icon-btn" onClick={() => { setChatUnfolded(false); focusRight('strip'); }} title={t('swarmOut.runPage.fold')} aria-label={t('swarmOut.runPage.fold')} data-testid="run-chat-fold">
                    <span className="material-symbols-outlined icon-sm" aria-hidden>chevron_right</span></button>
                )}
                <SwarmOutNewSession hasContent={messages.length > 0} block={swarmOutBlock}
                  long={swarmOutLong} onStart={startSwarmOutFresh} />
              </span>
            </div>
          )}
          {isHiveTab(activeTabId) && (
            <SessionHead named={hiveNameRef} sid={activeHiveSid} title={activeTabTitle ?? ''} onBack={showDispatchChatRef.current}
              state={hiveOff?.why === 'unreachable' ? 'away' : inputReadOnly ? 'readOnly' : isStreaming ? 'running' : 'open'} />
          )}
          <ErrorBoundary variant="tab">
          {agentLoadError ? (
            <div className="flex-1 flex items-center justify-center">
              <div className="text-center max-w-md">
                <span className="material-symbols-outlined icon-xl text-red-500 mb-4">error</span>
                <h2 className="text-xl font-semibold text-[var(--color-text)] mb-2">{t('chat.agentLoadFailed', 'Failed to Load Agent')}</h2>
                <p className="text-[var(--color-text-muted)] mb-4">{agentLoadError}</p>
                <button
                  onClick={() => window.location.reload()}
                  className="btn-lg btn-primary transition-colors"
                >
                  <span className="material-symbols-outlined icon-md">refresh</span>
                  {t('common.button.retry', 'Retry')}
                </button>
              </div>
            </div>
          ) : !selectedAgentId ? (
            <div className="flex-1 flex items-center justify-center">
              <div className="text-center">
                <Spinner size="lg" />
                <p className="text-[var(--color-text-muted)] mt-4">{t('chat.loadingAgent', 'Loading agent...')}</p>
              </div>
            </div>
          ) : !messagesReady ? (
            // First load only. A later history fetch keeps every TabView mounted
            // (their scroll and parsed content survive); the loading tab shows
            // its own spinner (TabView isLoadingHistory).
            <div className="flex-1 flex items-center justify-center">
              <div className="text-center">
                <Spinner size="lg" />
                <p className="text-[var(--color-text-muted)] mt-4">{t('common.status.loading')}</p>
              </div>
            </div>
          ) : (
            <>
              {/* Messages — one keep-mounted TabView per open tab (Step 5.1).
                  Only the active tab is visible (display:none otherwise); each
                  reads its OWN per-tab MessageStore, so switching is a pure
                  visibility toggle — zero remount, zero markdown re-parse.
                  Per-tab values come from tabMapRef (authoritative); the active
                  tab additionally uses the freshest React-state values. */}
              {openTabs.map((tab) => {
                const ts = tabMapRef.current.get(tab.id);
                const active = tab.id === activeTabId;
                return (
                  // A Hive tab's content comes from the Hive: its paths do not open
                  // here and an over-long command cannot be approved (design §7, §6.4).
                  <RemoteContentContext.Provider key={tab.id} value={isHiveTab(tab.id)}>
                  <ReadOnlyContext.Provider value={isHiveTab(tab.id) && inputReadOnly}>
                  <ChatTabContext.Provider value={tab.id}>
                  <TabView
                    key={tab.id}
                    tabId={tab.id}
                    isActive={active}
                    messages={ts?.messages ?? []}
                    sessionId={active ? sessionId : ts?.sessionId}
                    isStreaming={active ? isStreaming : !!ts?.isStreaming}
                    pendingQuestion={active ? pendingQuestion : (ts?.pendingQuestion ?? null)}
                    activeTabPendingQuestion={ts?.pendingQuestion ?? null}
                    pendingPermissionRequestId={active ? pendingPermissionRequestId : (ts?.pendingPermissionRequestId ?? null)}
                    contextWarning={active ? contextWarning : (ts?.contextWarning ?? null)}
                    isReconnecting={ts?.isReconnecting}
                    isResuming={ts?.isResuming}
                    turnPhase={ts?.turnPhase}
                    isWaitingForBusy={active ? isWaitingForBusy : false}
                    isBackendOffline={health.status === 'disconnected'}
                    onCancelBusyWait={cancelBusyWait}
                    hasMoreMessages={active ? hasMoreMessages : false}
                    isLoadingOlderMessages={active ? isLoadingOlderMessages : false}
                    isLoadingHistory={active && isLoadingHistory}
                    onLoadOlder={loadOlderMessages}
                    onAnswerQuestion={stableHandleAnswerQuestion}
                    onPermissionDecision={stableHandlePermissionDecision}
                    onEscalationSelect={handleEscalationSelect}
                    onCancelQueued={handleCancelQueued}
                    onRetrySend={handleRetrySend}
                    onContinue={handleContinue}
                    onRetryQueueTimeout={handleRetryQueueTimeout}
                    empty={isHiveTab(tab.id) ? hiveEmpty : undefined}
                  />
                  </ChatTabContext.Provider>
                  </ReadOnlyContext.Provider>
                  </RemoteContentContext.Provider>
                );
              })}

              {/* This tab's own notices (tab/session-scoped; system-level
                  notices stay in the top-right toast stack). The bar reads the
                  tab's session from tabMapRef itself. */}
              <TabNoticeBar tabId={activeTabId} getTab={getNoticeTarget} />

              {/* Rate limit countdown indicator */}
              {isLimited('/chat') && chatRateLimitCountdown > 0 && (
                <div className="chat-gutter py-2">
                  <div className="chat-column text-sm text-yellow-400 flex items-center gap-2">
                    <span className="material-symbols-outlined icon-xs">schedule</span>
                    {t('ui.ChatPage.rateLimitedResuming', { seconds: chatRateLimitCountdown })}
                  </div>
                </div>
              )}

              {/* Is the work finished? Not where nothing can be sent (a read-only Hive tab) */}
              {!inputReadOnly && (
                <TaskStateLine task={activeTabId ? taskStates[activeTabId] : undefined} canSend={!inputDisabled}
                  onContinue={handleContinue} onStopBackground={stableStopBackground} />
              )}

              {/* Input Area — an accepted Swarm Out run's Hive session is read-only */}
              {inputReadOnly ? hiveOff !== null && messages.length === 0 && !isLoadingHistory ? null : (
                <div className="chat-column py-3 text-[12.5px] text-[var(--color-text-muted)] text-center border-t border-[var(--color-border)]"
                  data-testid="hive-tab-read-only" data-why={readOnlyLine}>
                  {t(`swarmOut.hiveTab.${readOnlyLine}`)}
                  {readOnlyLine === 'unreachable' && activeTabId && sessionId && (
                    <button type="button" className="btn-sm btn-secondary ml-3" data-testid="hive-tab-retry"
                      onClick={() => startHiveRelay(activeTabId, sessionId)}>
                      {t('swarmOut.hiveTab.tryAgain')}</button>
                  )}
                </div>
              ) : <ChatInput
                inputValue={inputValue}
                onInputChange={setInputValue}
                onSend={handleSendMessage}
                onStop={handleStop}
                isStreaming={isStreaming || isSending}
                isExpanded={isExpanded}
                onExpandedChange={setIsExpanded}
                selectedAgentId={selectedAgentId}
                attachments={attachments}
                onAddFiles={addFiles}
                onCaptureError={(msg) => {
                  // Screenshot capture runs from the shared input; the error is
                  // shown on the tab that is active when it fails.
                  const tab = activeTabIdRef.current ? tabMapRef.current.get(activeTabIdRef.current) : undefined;
                  tabNoticeStore.post(tab, tab?.sessionId, { id: 'capture-failed', severity: 'error', message: msg, autoDismissMs: 8000 });
                }}
                onRemoveFile={removeAttachment}
                onInjectedFiles={setCommentImages}
                isProcessingFiles={isProcessingFiles}
                fileError={fileError}
                canAddMore={canAddMore}
                sessionId={sessionId}
                contextPct={contextWarning?.pct ?? null}
                contextLevel={contextWarning?.level ?? null}
                promptMetadata={promptMetadata}
                disabled={inputDisabled}
                activeTabIdRef={activeTabIdRef}
                inputValueMapRef={inputValueMapRef}
                onInputValueChange={(tabId: string, value: string) => {
                  inputValueMapRef.current.set(tabId, value);
                }}
                onRefreshContext={() => setShowRefreshModal(true)}
                skills={skills}
                voiceConversationState={voiceConversation.state}
                onVoiceConversationToggle={voiceConversation.toggle}
                onVoiceConversationInterrupt={voiceConversation.interrupt}
                placeholder={swarmOutActive ? t('swarmOut.fresh.placeholder') : isHiveTab(activeTabId) ? t('swarmOut.runPage.write') : undefined}
              />}
            </>
          )}
          </ErrorBoundary>
        </div>

        {chatFolded && (
          <ChatStrip state={dispatchState} onOpen={showDispatchChatRef.current}
            onSession={behindFile ? () => { void handleTabSelect(behindFile); focusRight('box'); } : undefined} />
        )}

        {/* Canvas — the session's output surface (bugs 2+3). Mounted HERE, inside
            the flex row BELOW ChatHeader and to the RIGHT of the chat area, so it
            visibly belongs to the CURRENT tab (the tab bar spans above it). State
            is per-tab via useCanvasHost. ALWAYS mounted (run_a263e967): the former
            `{canvas.isOpen && …}` gate made the right column VANISH on an empty tab;
            now the panel is always present and renders a resident 38px entry rail
            when !isOpen (see FileViewerPanel's isOpen=false branch). isOpen is passed
            as a prop — its SEMANTICS are unchanged (ChatHeader pill + agent SENSE
            still read canvas.isOpen), it only selects the panel's render branch. */}
        {/* The Canvas has its own boundary: a renderer that throws on one file shows the
            error in the Canvas, not "Something went wrong" over the whole app. No key: a
            remount would replay the width reveal and drop the content cache. */}
        <ErrorBoundary variant="region">
        {/* behind an open page the Canvas keeps its state and takes no keys */}
        <CanvasShown.Provider value={!activeOverlay}>
          <FileViewerPanel
            // tabScopeKey (NOT a React `key`): FileViewer keeps its OWN internal
            // tab list (useFileViewerTabs, append-only) that must clear on chat-tab
            // switch so tab A's files don't bleed into tab B. Passing activeTabId
            // as tabScopeKey clears that list WITHOUT remounting — a `key` remount
            // (the first cut) replayed the 220ms width-reveal AND dropped the
            // content cache on every switch (E2E finding, run_0fb40bbc).
            tabScopeKey={activeTabId ?? undefined}
            initialFile={canvas.file ?? undefined}
            onClose={canvas.close}
            pinned={canvas.pinned}
            onTogglePin={canvas.togglePin}
            canvasTab={canvas.canvasTab}
            onCanvasTabChange={canvas.setCanvasTab}
            // the Runs tab lists the runs this tab's session dispatched (a primitive)
            // the active tab's own: while a switch loads its history, `sessionId` is still
            // the previous tab's, and a comment on a file is kept with this session
            runsSessionId={(activeTabId ? getTabState(activeTabId)?.sessionId : sessionId) ?? null}
            fileDirty={canvas.fileDirty}
            onFileDirtyChange={canvas.setFileDirty}
            onViewChange={canvas.setFileView}
            pendingOpen={canvas.pendingOpen}
            onResolvePending={canvas.resolvePending}
            referencedFiles={canvas.referencedFiles}
            // Bug 2: per-tab collapse state (railed/outputsCollapsed) — stable refs
            // (memoized slice + useCallback) so the load-bearing memo below is intact.
            collapse={canvas.collapse}
            setCollapse={canvas.setCollapse}
            isOpen={canvas.isOpen}
            turnRunning={isStreaming}
            onRevealCanvas={canvas.reveal}
            // the chat's strip while the Canvas has the row (primitives: the memo holds)
            chatState={pendingQuestion || pendingPermissionRequestId ? 'waiting' : isStreaming ? 'working' : 'idle'}
            leftMin={chatFolded ? SWARM_OUT_CHAT.DASHBOARD_MIN + CHAT_STRIP_WIDTH
              : onSwarmOut ? SWARM_OUT_CHAT.MIN_WIDTH + SWARM_OUT_CHAT.DASHBOARD_MIN : undefined}
          />
        </CanvasShown.Provider>
        </ErrorBoundary>

        {/* SwarmRadar removed (2026-08-02): all 3 sections have live replacements —
            Changes → Canvas (CanvasOutputRail), Attention → ChatHeader AlertsPill
            (same useRadarAttention poll → attentionItems), Jobs & Runs → left-nav
            overlay (swarm:show-jobs). Right column width reclaimed for chat. */}

        {/* History migrated to OverlayHost registry (M3) — self-fetches its reactive
            session data; resume/delete/agentId reach it via the ctx bridge. */}

        {/* ToDo / Jobs & Runs / Pipeline / Pollinate migrated to the OverlayHost
            registry (M4, overlaySurfaces.tsx). Dispatch reaches them via the ctx
            bridge: ToDo uses dispatchTodo (work-packet), the other three use
            dispatchPrompt — both ChatPage-owned (handleDispatchTodo /
            handleDispatchJobPrompt), published through setOverlayCtxBridge. */}

        {/* OverlayHost — the open page. Mounted here, inside the content row, so it covers
            the row and nothing else: the sign-in problem line and the bar above it stay.
            It reads only OverlayContext and ExplorerContext (both wrap ChatPage): a DOM
            descendant, never a state child. */}
        <OverlayHost />
      </div>

      {/* Modals */}
      <FilePreviewModal isOpen={!!previewFile} onClose={() => setPreviewFile(null)} agentId={selectedAgentId || ''} file={previewFile} basePath={effectiveBasePath} />
      <RefreshContextModal
        isOpen={showRefreshModal}
        onClose={() => setShowRefreshModal(false)}
        onConfirm={handleRefreshContext}
        isLoading={isRefreshing}
      />
    </div>
    </ChatDropZone>
  );
}
