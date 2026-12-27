import { useRef, useCallback, useEffect } from 'react';
import { useTranslation } from 'react-i18next';
import type { OpenTab } from '../types';
import { MAX_CHAT_TABS, normalTabs } from '../swarmOut';
import type { TabStatus } from '../../../hooks/useUnifiedTabState';
import { SessionTab } from './SessionTab';
import type { TabTaskState } from '../useTaskStates';
import { openCanvasRuns } from '../../../utils/canvasRuns';

interface SessionTabBarProps {
  tabs: OpenTab[];
  activeTabId: string | null;
  onTabSelect: (tabId: string) => void;
  onTabClose: (tabId: string) => void;
  tabStatuses?: Record<string, TabStatus>;
  /** Each tab's task state and runs mark (useTaskStates), by tab id. */
  taskStates?: Record<string, TabTaskState>;
  /** New-session "+" — rendered at the TAIL of the tab strip. Omit to hide it. */
  onNewTab?: () => void;
  /** Disables the tail "+" when the tab limit is reached. */
  isNewTabDisabled?: boolean;
}

/**
 * The strip of the person's own chats. Tabs keep a readable width; past the space there
 * is, the list scrolls sideways (its cut edge fades, `data-more-*`) while the "+" stays.
 * Supports keyboard navigation with arrow keys following WAI-ARIA tabs pattern.
 * Each tab whose session dispatched runs still unsettled gets its runs mark
 * (part of its task state, useTaskStates); a click on it selects the tab and opens its Canvas on Runs.
 *
 * Validates: Requirements 1.2
 */
export function SessionTabBar({
  tabs,
  activeTabId,
  onTabSelect,
  onTabClose,
  tabStatuses,
  taskStates,
  onNewTab,
  isNewTabDisabled,
}: SessionTabBarProps) {
  const { t } = useTranslation();
  const tabRefs = useRef<Map<string, HTMLDivElement>>(new Map());

  const setTabRef = useCallback((tabId: string, element: HTMLDivElement | null) => {
    if (element) {
      tabRefs.current.set(tabId, element);
    } else {
      tabRefs.current.delete(tabId);
    }
  }, []);

  const focusTab = useCallback((tabId: string) => {
    const tabElement = tabRefs.current.get(tabId);
    if (tabElement) {
      tabElement.focus();
      // Scroll the tab into view (guard for test environment)
      tabElement.scrollIntoView?.({ behavior: 'smooth', block: 'nearest', inline: 'nearest' });
    }
  }, []);

  // Auto-scroll the active tab into view on mount and when activeTabId changes.
  // Handles the app-restart scenario where the active tab (e.g. tab 6) is
  // off-screen in the scrollable tab bar after restore from open_tabs.json.
  useEffect(() => {
    if (!activeTabId) return;
    // Use rAF to ensure the DOM has laid out before scrolling
    requestAnimationFrame(() => {
      const el = tabRefs.current.get(activeTabId);
      el?.scrollIntoView?.({ behavior: 'smooth', block: 'nearest', inline: 'nearest' });
    });
  }, [activeTabId]);

  const handleKeyDown = useCallback((e: React.KeyboardEvent, currentTabId: string) => {
    const currentIndex = tabs.findIndex(tab => tab.id === currentTabId);
    if (currentIndex === -1) return;

    let targetIndex: number | null = null;

    switch (e.key) {
      case 'ArrowLeft':
        e.preventDefault();
        // Move to previous tab, wrap to end if at first
        targetIndex = currentIndex > 0 ? currentIndex - 1 : tabs.length - 1;
        break;
      case 'ArrowRight':
        e.preventDefault();
        // Move to next tab, wrap to start if at last
        targetIndex = currentIndex < tabs.length - 1 ? currentIndex + 1 : 0;
        break;
      case 'Home':
        e.preventDefault();
        // Move to first tab
        targetIndex = 0;
        break;
      case 'End':
        e.preventDefault();
        // Move to last tab
        targetIndex = tabs.length - 1;
        break;
      default:
        return;
    }

    if (targetIndex !== null && tabs[targetIndex]) {
      focusTab(tabs[targetIndex].id);
    }
  }, [tabs, focusTab]);

  // The faded edges: written on the element from the scroll position, never through React
  // state, so scrolling the strip re-renders nothing.
  const listRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = listRef.current;
    if (!el) return undefined;
    const update = () => {
      el.toggleAttribute('data-more-left', el.scrollLeft > 2);
      el.toggleAttribute('data-more-right', el.scrollLeft + el.clientWidth < el.scrollWidth - 2);
    };
    update();
    // a plain mouse wheel moves the strip too; instant: the next step of a smooth scroll
    // would start from where the last one had got to
    const wheel = (e: WheelEvent) => { if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) el.scrollBy({ left: e.deltaY, behavior: 'instant' }); };
    el.addEventListener('scroll', update, { passive: true });
    el.addEventListener('wheel', wheel, { passive: true });
    const ro = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(update) : null;
    ro?.observe(el);
    return () => { el.removeEventListener('scroll', update); el.removeEventListener('wheel', wheel); ro?.disconnect(); };
  }, [tabs]);

  // why no more tabs: every one there can be is open, or free memory allows no more
  const limit = normalTabs(tabs).length >= MAX_CHAT_TABS ? t('chat.tabsFull', { count: MAX_CHAT_TABS }) : t('chat.tabLimitReached');
  const fresh = t('chat.newSession', 'New Session');
  return (
    // The "+" is a sibling of the tablist (WAI-ARIA keeps tablist children tabs-only) and
    // stays in view while the list scrolls.
    <div className="chat-tab-bar" data-testid="session-tab-bar">
      <div ref={listRef} role="tablist" aria-label={t('ui.SessionTabBar.tabsLabel')} className="chat-tab-list" data-strand="tabs">
        {tabs.map((tab, index) => (
          <SessionTab
            key={tab.id}
            tab={tab}
            index={index}
            isActive={tab.id === activeTabId}
            onSelect={onTabSelect}
            onClose={onTabClose}
            status={tabStatuses?.[tab.id]}
            onKeyDown={(e) => handleKeyDown(e, tab.id)}
            ref={(el) => setTabRef(tab.id, el)}
            task={taskStates?.[tab.id]}
            onOpenRuns={tab.sessionId ? () => openCanvasRuns({ tabId: tab.id, sessionId: tab.sessionId as string }) : undefined}
          />
        ))}
      </div>

      {onNewTab && (
        <button
          type="button"
          // aria-disabled (NOT the native `disabled` attr): a disabled button
          // emits no pointer events, so its explanatory title/hover never
          // renders. aria-disabled keeps it hoverable + AT-announced; the
          // onClick guard makes it a no-op when at the tab limit.
          onClick={isNewTabDisabled ? undefined : onNewTab}
          aria-disabled={!!isNewTabDisabled}
          aria-label={isNewTabDisabled ? limit : fresh}
          title={isNewTabDisabled ? limit : fresh}
          className="chat-tab-new"
        >
          <span className="material-symbols-outlined icon-md" aria-hidden>add</span>
        </button>
      )}
    </div>
  );
}
