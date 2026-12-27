import type { CSSProperties } from 'react';
import { useTranslation } from 'react-i18next';
import type { OpenTab } from '../types';
import type { TabStatus } from '../../../hooks/useUnifiedTabState';
import type { TabTaskState } from '../useTaskStates';
import { SessionTabBar } from './SessionTabBar';
import { SessionTab } from './SessionTab';
import { TabStatusIndicator } from './TabStatusIndicator';
import { SWARM_OUT_TAB_ID, hiveTabOf, isHiveTab, isSwarmOutTab, normalTabs } from '../swarmOut';
import { swarmOutBar } from '../../../components/swarm-out/barSlot';
import { goChats } from '../../../stores/mainPlaceStore';
import { closeOpenOverlays } from '../../../components/layout/useExclusiveOverlay';
import { PLACES, type PlaceId } from '../../../components/layout/navTable';
import { pageBar } from '../../../components/layout/pageBar';
import { useHealth } from '../../../contexts/HealthContext';

interface ChatHeaderProps {
  /** The place whose page is open over the chats, if one is: its bar takes this row. */
  page?: PlaceId | null;
  /** The page's name was clicked: back to the first view of that place. */
  onPageHome?: () => void;
  // Tab management
  openTabs: OpenTab[];
  activeTabId: string | null;
  onTabSelect: (tabId: string) => void;
  onTabClose: (tabId: string) => void;
  onNewSession: () => void;

  // Fix 8: Tab status indicators
  tabStatuses?: Record<string, TabStatus>;
  /** Each open tab's task state (useTaskStates), by tab id. */
  taskStates?: Record<string, TabTaskState>;

  // Dynamic tab scaling — disabled "+" button when at limit
  /** True when open tab count >= dynamic max tabs (disables the "+" button). */
  isNewTabDisabled?: boolean;

  // Canvas outputs affordance (run_9e42c066) — when the active tab has produced
  // outputs but Canvas is CLOSED, show an unobtrusive "N outputs" pill so a run's
  // deliverables are visible without the Canvas being open. Clicking opens Canvas.
  /** Number of output rows for the active tab (from the resident useCanvasHost store). */
  outputCount?: number;
  /** outputCount at the last time this tab's Canvas was open (run_9dd59523). The pill
   *  shows only when outputCount > this, so it stops nagging once outputs are reviewed. */
  lastSeenOutputCount?: number;
  /** Whether Canvas is currently open (pill only shows when it is NOT). */
  canvasOpen?: boolean;
  /** Open Canvas on the active tab (dispatches swarm:open-canvas). */
  onOpenCanvas?: () => void;
}

/** Health pill chrome. Tones use theme variables only (light and dark, index.css):
 *  the tint is the status colour at 10% over the chrome; the text is the status colour
 *  mixed 60/40 with --color-text, because the plain status colour on that tint is below
 *  4.5:1 in the light theme (error 3.7, warning 2.6). Mixed: light 6.3 / 4.7, dark 6.4 / 8.6. */
const PILL = 'flex items-center gap-1.5 px-2 py-1 rounded-md text-small font-semibold mr-2';
const DOT = 'w-2 h-2 rounded-full animate-pulse';
const TONE = {
  error: {
    pill: 'bg-[color-mix(in_srgb,var(--color-status-error)_10%,transparent)] text-[color-mix(in_srgb,var(--color-status-error)_60%,var(--color-text))]',
    dot: 'bg-[var(--color-status-error)]',
  },
  warning: {
    pill: 'bg-[color-mix(in_srgb,var(--color-status-warning)_10%,transparent)] text-[color-mix(in_srgb,var(--color-status-warning)_60%,var(--color-text))]',
    dot: 'bg-[var(--color-status-warning)]',
  },
} as const;

/** The bar's way back, with how the person's chats are doing: how many work, how many wait. */
function BackToChats({ tabs, taskStates }: { tabs: OpenTab[]; taskStates?: Record<string, TabTaskState> }) {
  const { t } = useTranslation();
  const kinds = tabs.map((tab) => taskStates?.[tab.id]?.state.kind);
  const working = kinds.filter((k) => k === 'running').length;
  const waiting = kinds.filter((k) => k === 'waits_for_you').length;
  return (
    <button type="button" className="swarm-out-back" onClick={() => { closeOpenOverlays(); goChats(); }} title={t('ui.ChatHeader.backToChats')} data-testid="back-to-chats">
      <span className="material-symbols-outlined icon-sm" aria-hidden>arrow_back</span>
      {t('ui.ChatHeader.chats')}
      {working > 0 && (
        <span className="inline-flex items-center gap-1 tabular-nums" aria-label={t('ui.ChatHeader.chatsWorking', { count: working })} data-testid="back-working">
          <span className="state-spin" aria-hidden />{working}
        </span>
      )}
      {waiting > 0 && (
        <span className="inline-flex items-center gap-1 tabular-nums" aria-label={t('ui.ChatHeader.chatsWaiting', { count: waiting })} data-testid="back-waiting">
          <span className="state-disc state-disc--ask" aria-hidden>?</span>{waiting}
        </span>
      )}
    </button>
  );
}

/**
 * ChatHeader — the row above the content, one of three:
 *
 * - **The chats** (`chat-tab-bar`): the person's own tabs and "+" (SessionTabBar).
 * - **Swarm Out** (`swarm-out-bar`), while its tab or a Hive session opened from it is
 *   shown: its own colour instead of the tabs, so it never reads as one more chat. It holds
 *   the way back to the chats, the dashboard's views and where tasks can run (the dashboard
 *   fills `swarmOutBar`), and the open Hive session, which is Swarm Out's child: while it is
 *   the one shown, the way back leads to Swarm Out.
 * - **An open page** (`page-bar`): the same bar in the place's own colour, with its name;
 *   the page fills the rest (`pageBar`: its tabs, its views; OverlayHost).
 *
 * The right end of all three holds the outputs pill and the health warning (shown when not
 * connected). The rows have one height, so moving between them shifts nothing.
 */
export function ChatHeader({
  page = null,
  onPageHome,
  openTabs,
  activeTabId,
  onTabSelect,
  onTabClose,
  onNewSession,
  tabStatuses,
  taskStates,
  isNewTabDisabled,
  outputCount = 0,
  lastSeenOutputCount = 0,
  canvasOpen = false,
  onOpenCanvas,
}: ChatHeaderProps) {
  const { t } = useTranslation();
  const { health } = useHealth();
  // Show only UNSEEN outputs (run_9dd59523): once the user opened Canvas and reviewed,
  // lastSeenOutputCount caught up to outputCount → pill hides; it reappears only when a
  // NEW output pushes outputCount above what was last seen. (Was `outputCount > 0`, which
  // nagged for the whole session.)
  const showOutputsPill = !page && outputCount > lastSeenOutputCount && !canvasOpen;
  const chats = normalTabs(openTabs);
  const hiveTab = hiveTabOf(openTabs);
  const inHive = isHiveTab(activeTabId);
  const onSwarmOut = isSwarmOutTab(activeTabId) || inHive;
  const swarmOutTask = taskStates?.[SWARM_OUT_TAB_ID];
  const hive = hiveTab && (
    <div role="tablist" aria-label={t('ui.ChatHeader.hiveSession')} className="min-w-0">
      <SessionTab tab={hiveTab} isActive={inHive} onSelect={onTabSelect} onClose={onTabClose}
        status={tabStatuses?.[hiveTab.id]} task={taskStates?.[hiveTab.id]} variant="hive" />
    </div>
  );

  return (
    <div className={page || onSwarmOut ? 'app-bar swarm-out-bar' : 'app-bar'} data-testid={page ? 'page-bar' : onSwarmOut ? 'swarm-out-bar' : 'chat-bar'}
      style={{ '--bar-tint': PLACES[page ?? 'swarm-out'].tint } as CSSProperties}
      data-strand={page || onSwarmOut ? 'bar' : undefined}>
      {page ? (
        <>
          <BackToChats tabs={chats} taskStates={taskStates} />
          <h1 className="swarm-out-title" data-testid="page-title">
            <button type="button" onClick={onPageHome} title={t(PLACES[page].labelKey)} data-testid="page-home">
              <span className="material-symbols-outlined icon-md" aria-hidden>{PLACES[page].glyph}</span><span className="bar-name">{t(PLACES[page].labelKey)}</span>
            </button>
          </h1>
          <div ref={pageBar.ref} className="flex flex-1 min-w-0 items-center gap-3" />
        </>
      ) : !onSwarmOut ? (
        <SessionTabBar
          tabs={chats}
          activeTabId={activeTabId}
          onTabSelect={onTabSelect}
          onTabClose={onTabClose}
          tabStatuses={tabStatuses}
          taskStates={taskStates}
          onNewTab={onNewSession}
          isNewTabDisabled={isNewTabDisabled}
        />
      ) : inHive ? (
        <>
          <button type="button" className="swarm-out-back" onClick={() => onTabSelect(SWARM_OUT_TAB_ID)}
            title={t('ui.ChatHeader.backToSwarmOut')} data-testid="back-to-swarm-out">
            <span className="material-symbols-outlined icon-sm" aria-hidden>arrow_back</span>{t(PLACES['swarm-out'].labelKey)}
          </button>
          {hive}
        </>
      ) : (
        <>
          <BackToChats tabs={chats} taskStates={taskStates} />
          <h1 className="swarm-out-title">
            <span className="material-symbols-outlined icon-md" aria-hidden>{PLACES['swarm-out'].glyph}</span><span className="bar-name">{t(PLACES['swarm-out'].labelKey)}</span>
            {swarmOutTask && <TabStatusIndicator state={swarmOutTask.state} />}
          </h1>
          <div ref={swarmOutBar.ref} className="flex flex-1 min-w-0 items-center gap-3" />
          {hive}
        </>
      )}

      {/* Right Section: Outputs pill + Health Warning (pushed to the far right) */}
      <div className="flex items-center gap-1 flex-shrink-0 ml-auto">
        {/* Canvas outputs pill (run_9e42c066) — shown ONLY when the active tab has
            outputs AND Canvas is closed, so a run's deliverables are never invisible.
            Click opens Canvas in the current tab (in-band, mirrors the AlertsPill
            pattern — NOT a separate notification surface). */}
        {showOutputsPill && (
          <button
            type="button"
            onClick={onOpenCanvas}
            className="btn-sm btn-soft mr-2 transition-colors"
            title={t('canvas.openOutputs', 'Open Canvas to review outputs')}
            aria-label={t('ui.ChatHeader.outputsOpenCanvas', { count: outputCount })}
            data-testid="chat-header-outputs-pill"
          >
            <span className="material-symbols-outlined icon-xs">draft</span>
            {t('ui.ChatHeader.outputs', { count: outputCount })}
          </button>
        )}
        {/* Health warning — only shown for non-connected states (BottomBar handles normal status) */}
        {health.status === 'disconnected' && (
          <div
            className={`${PILL} ${TONE.error.pill}`}
            role="status"
            data-testid="health-pill"
            title={health.issue?.detail}
            aria-label={health.issue?.detail ?? t('health.disconnected', 'SwarmAI offline')}
          >
            <span className={`${DOT} ${TONE.error.dot}`} />
            {health.issue?.short ?? t('health.disconnected', 'SwarmAI offline')}
          </div>
        )}
        {health.status === 'initializing' && (
          <div
            className={`${PILL} ${TONE.warning.pill}`}
            role="status"
            aria-label={t('health.initializing', 'Starting up...')}
          >
            <span className={`${DOT} ${TONE.warning.dot}`} />
            {t('health.initializing', 'Starting up...')}
          </div>
        )}
        {/* 'degraded' (run_13094a88): daemon ALIVE but a probe was briefly missed.
            Amber "reconnecting" hint — inputs stay usable (NOT the red offline state). */}
        {health.status === 'degraded' && (
          <div
            className={`${PILL} ${TONE.warning.pill}`}
            role="status"
            data-testid="health-pill"
            title={health.issue?.detail}
            aria-label={health.issue?.detail ?? t('health.degraded', 'Reconnecting…')}
          >
            <span className={`${DOT} ${TONE.warning.dot}`} />
            {health.issue?.short ?? t('health.degraded', 'Reconnecting…')}
          </div>
        )}
      </div>
    </div>
  );
}

