/* eslint-disable react-refresh/only-export-components */
import { createContext, useCallback, useContext, useState, useMemo, ReactNode } from 'react';

// Session metadata displayed in the TopBar context bar
export interface ActiveSessionMeta {
  topic: string;
  contextPct: number | null;
  fileCount: number;
  agentName: string;
  /** Active-tab backend session id — undefined before a session exists.
   *  Lets layout-level consumers (Canvas output surface) key on the current
   *  session without prop-threading through ChatPage. Reuses this existing
   *  context rather than adding a new provider (Canvas run M1, 2026-08-02). */
  sessionId?: string;
  /** Active-tab id — STABLE per tab (exists before the session resolves), unlike
   *  sessionId which also changes undefined→resolved on a new tab's first message.
   *  Canvas uses tabId (not sessionId) as the "tab switched" signal to reset its
   *  state, so it can't falsely clear the open file mid-first-message. */
  tabId?: string;
}

// ── Session Meta Context (separate to avoid re-rendering layout consumers) ──
interface SessionMetaContextValue {
  activeSessionMeta: ActiveSessionMeta | null;
  setActiveSessionMeta: (meta: ActiveSessionMeta | null) => void;
}

const SessionMetaContext = createContext<SessionMetaContextValue | undefined>(undefined);

/** Read session metadata (TopBar, BottomBar). Isolated from LayoutContext to
 *  prevent high-frequency meta updates from re-rendering the entire layout tree. */
export function useSessionMeta(): SessionMetaContextValue {
  const ctx = useContext(SessionMetaContext);
  if (!ctx) throw new Error('useSessionMeta must be used within a LayoutProvider');
  return ctx;
}

// Layout context value interface
export interface LayoutContextValue {
  // The settings page to show (settings/settingsPages: a page, or an older id that opens a
  // part of one), and how many times one was asked for: the same link followed again goes
  // to its part again
  settingsTab: string | undefined;
  setSettingsTab: (tab: string | undefined) => void;
  settingsAsked: number;

  // Bots deep-link (a Need You row about a Bot → that Bot and tab); read once by the
  // Bots overlay when it opens, then cleared (common/settingsEvents OPEN_BOT_EVENT)
  botsTarget: BotsTarget | undefined;
  setBotsTarget: (target: BotsTarget | undefined) => void;
}

/** Where Bots opens (common/settingsEvents OPEN_BOT_EVENT): the Bot, its page, the Inbox
 *  item on the Inbox Bot, or an old link's thread (design 2026-12-01-bots-entry-closeout §5.1). */
export interface BotsTarget { bot: string; tab?: 'work' | 'report' | 'settings'; item?: string; thread?: string }

// Create the context
const LayoutContext = createContext<LayoutContextValue | undefined>(undefined);

// Provider props
interface LayoutProviderProps {
  children: ReactNode;
}

export function LayoutProvider({ children }: LayoutProviderProps) {
  const [{ settingsTab, settingsAsked }, setSettings] = useState<{ settingsTab?: string; settingsAsked: number }>({ settingsAsked: 0 });
  const setSettingsTab = useCallback((tab: string | undefined) =>
    setSettings((was) => ({ settingsTab: tab, settingsAsked: was.settingsAsked + 1 })), []);
  const [botsTarget, setBotsTarget] = useState<BotsTarget | undefined>(undefined);

  // TopBar session context -- ChatPage writes, TopBar/BottomBar read.
  // Hosted in a SEPARATE context (SessionMetaContext) so high-frequency
  // updates don't re-render the entire layout tree.
  const [activeSessionMeta, setActiveSessionMeta] = useState<ActiveSessionMeta | null>(null);
  const sessionMetaValue = useMemo<SessionMetaContextValue>(() => ({
    activeSessionMeta,
    setActiveSessionMeta,
  }), [activeSessionMeta]);


  const value: LayoutContextValue = useMemo(() => ({
    settingsTab,
    setSettingsTab,
    settingsAsked,
    botsTarget,
    setBotsTarget,
  }), [
    settingsTab,
    setSettingsTab,
    settingsAsked,
    botsTarget,
    setBotsTarget,
  ]);

  return (
    <LayoutContext.Provider value={value}>
      <SessionMetaContext.Provider value={sessionMetaValue}>
        {children}
      </SessionMetaContext.Provider>
    </LayoutContext.Provider>
  );
}

// Custom hook to use the layout context
export function useLayout() {
  const context = useContext(LayoutContext);
  if (context === undefined) {
    throw new Error('useLayout must be used within a LayoutProvider');
  }
  return context;
}

// Export constants for use in other components
export const LAYOUT_CONSTANTS = {
  // A10 redesign (run_1aab916c): the left nav is a 150px row-card column
  // (was a 44px icon rail).
  LEFT_SIDEBAR_WIDTH: 160,
  // The chat column is a raised sheet (.app-sheet in index.css) inset this many px
  // from the top, right and bottom of its row. Keep in lockstep with that rule.
  SHEET_INSET: 6,
} as const;
