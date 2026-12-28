import { ReactNode, useState, useCallback, useRef, useEffect } from 'react';
import { getCurrentWindow } from '@tauri-apps/api/window';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import { LayoutProvider, useLayout, type BotsTarget } from '../../contexts/LayoutContext';
import { BottomBar } from './BottomBar';
import { TerminalProvider, useTerminal, useTerminalHotkey } from '../../contexts/TerminalContext';
import { OverlayProvider, useOverlay } from '../../contexts/OverlayContext';
import './overlaySurfaces'; // side-effect: registers fullscreen surfaces with the registry
import { LeftNav } from './LeftNav';
import { SwarmFlow } from './SwarmFlow';
import TerminalPanel from '../terminal/TerminalPanel';
import { ErrorBoundary } from '../common/ErrorBoundary';
import { terminalLocation } from '../../stores/terminalLocation';
import { keyOfCwd } from '../../stores/TerminalStore';
import { openShellWithCommand } from '../../stores/terminalRun';
import { EXPLORER_OPEN_TERMINAL } from '../../constants/explorerEvents';
import SwarmWorkspaceWarningDialog from '../common/SwarmWorkspaceWarningDialog';
import { OPEN_BOT_EVENT, OPEN_SETTINGS_EVENT, TERMINAL_RUN_EVENT, openBotTarget } from '../common/settingsEvents';
import type { FileTreeItem } from '../workspace-explorer/FileTreeNode';
import api from '../../services/api';
import { isDesktop } from '../../services/tauri';


// Minimum width for main chat panel to ensure usability
const MIN_MAIN_CHAT_PANEL_WIDTH = 300;



interface ThreeColumnLayoutProps {
  children: ReactNode;
}

// TopBar -- App-level intelligence bar.
// Shows: context ring (left), token usage metrics (right).
// Remains draggable for Tauri window move (macOS).
/** Billed tokens by kind (input not read from the cache, output, cache reads, cache
 *  writes) and the cache hit rate: cache reads over the input side, null with none. */
interface TokenKinds {
  input: number;
  output: number;
  cache_read: number;
  cache_write: number;
  cache_hit_rate: number | null;
}

interface TokenUsageData {
  /** every billed token: input + output + cache reads + cache writes, in millions */
  today_tokens_m: number;
  total_tokens_m: number;
  /** the CLI's own cost, summed per turn (not its running totals) */
  today_cost_usd: number;
  total_cost_usd: number;
  today?: TokenKinds;
  total?: TokenKinds;
}

const kCount = (n: number): string => (n >= 1e9 ? `${(n / 1e9).toFixed(2)}B` : n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${(n / 1e3).toFixed(1)}K` : String(n));
const usd = (v: number): string => `$${v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;

/** The hover of the token bar: per period, the cost and each kind of billed token. */
function tokenUsageTitle(u: TokenUsageData): string {
  const line = (name: string, cost: number, k?: TokenKinds) => [
    `${name}: ${usd(cost)}`,
    k ? `  input ${kCount(k.input)} · output ${kCount(k.output)} · cache read ${kCount(k.cache_read)} · cache write ${kCount(k.cache_write)}`
      + (k.cache_hit_rate == null ? '' : ` · cache hit ${Math.round(k.cache_hit_rate * 100)}%`) : '',
  ].filter(Boolean).join('\n');
  return `${line('Today', u.today_cost_usd, u.today)}\n${line('Total', u.total_cost_usd, u.total)}`;
}

function formatTokens(m: number): string {
  if (m >= 1000) return `${(m / 1000).toFixed(1)}B`;
  if (m >= 1) return `${m.toFixed(1)}M`;
  if (m >= 0.01) return `${(m * 1000).toFixed(0)}K`;
  return '0';
}

function TopBar({ onOpenUsage }: { onOpenUsage?: () => void } = {}) {
  const { t } = useTranslation();
  const { data: tokenUsage } = useQuery<TokenUsageData>({
    queryKey: ['token-usage'],
    queryFn: async () => {
      const resp = await api.get<TokenUsageData>('/system/tokens/usage', { background: true });
      return resp.data;
    },
    refetchInterval: 30_000, // refresh every 30s
    staleTime: 10_000,
  });

  const handleMouseDown = async (e: React.MouseEvent) => {
    if (e.button === 0 && e.clientX > 80) {
      try {
        await getCurrentWindow().startDragging();
      } catch (err) {
        console.error('Failed to start dragging:', err);
      }
    }
  };

  const todayDisplay = tokenUsage ? formatTokens(tokenUsage.today_tokens_m) : '--';
  const totalDisplay = tokenUsage ? formatTokens(tokenUsage.total_tokens_m) : '--';

  return (
    <div
      onMouseDown={handleMouseDown}
      className="h-7 flex-shrink-0 select-none cursor-default flex items-center"
      data-tauri-drag-region
      data-testid="top-bar"
    >
      {/* Spacer for macOS traffic lights */}
      <div className="w-20 flex-shrink-0" />

      {/* Center: drag region (flexible spacer) */}
      <div className="flex-1" />

      {/* Right: token usage metrics — pr-5 (20px) keeps content away from window
          edge/resize handle. macOS has no right-side controls; Windows/Linux may
          have snap layout button area (~8px). 20px covers both safely. */}
      <button
        type="button"
        onMouseDown={(e) => e.stopPropagation()}
        onClick={onOpenUsage}
        className="flex items-center gap-2 pr-5 text-meta text-[var(--color-text-muted)] hover:text-[var(--color-text-secondary)] cursor-pointer"
        aria-label={t('ui.ThreeColumnLayout.usageLabel')}
        data-testid="top-bar-usage"
        title={tokenUsage ? t('ui.ThreeColumnLayout.usageTitle', { details: tokenUsageTitle(tokenUsage) }) : t('common.loading')}
      >
        <span className="text-body">&#x1FA99;</span>
        <span>{t('ui.ThreeColumnLayout.today')} <strong className="text-[var(--color-text-secondary)]">{todayDisplay}</strong>
          {tokenUsage && <span className="tabular-nums"> · {usd(tokenUsage.today_cost_usd)}</span>}</span>
        <span className="text-[var(--color-border)]">|</span>
        <span>{t('ui.ThreeColumnLayout.total')} <strong className="text-[var(--color-text-secondary)]">{totalDisplay}</strong>
          {tokenUsage && <span className="tabular-nums"> · {usd(tokenUsage.total_cost_usd)}</span>}</span>
      </button>
    </div>
  );
}

// Main Chat Panel with drop zone and context bar
interface MainChatPanelProps {
  children: ReactNode;
}

function MainChatPanel({ children }: MainChatPanelProps) {
  return (
    // `app-main` (index.css, "The shell"): the bar and the content row under it. It clips
    // nothing, so the sheets' shadows show; each sheet clips its own content. The
    // OverlayHost is not here but in ChatPage's content row, below the bar, so an open page
    // covers the content and never the tabs.
    <main
      className="app-main"
      style={{ minWidth: MIN_MAIN_CHAT_PANEL_WIDTH }}
    >
      {children}
    </main>
  );
}

// Inner layout component that uses the context
// (Canvas tab-scoping moved to ChatPage's useCanvasHost — the former
// `shouldResetCanvasOnTabChange` reset-on-switch guard is obsolete: Canvas state
// is now PRESERVED per tab, not reset. Per-tab restore is unit-tested in
// hooks/__tests__/useCanvasHost.test.ts.)

function ThreeColumnLayoutInner({ children }: ThreeColumnLayoutProps) {
  const { setSettingsTab, setBotsTarget } = useLayout();
  const { openOverlay, activeOverlay } = useOverlay();

  // Components that cannot reach the layout context (the credential banner, Need-You
  // rows, the account pages) dispatch OPEN_SETTINGS_EVENT (common/settingsEvents), which
  // we handle here, inside the providers that own the settings surface.
  // Settings is now a host overlay (M3-tail): set the deep-link tab, then openOverlay
  // (which fires the efferent BACK_TO_CHAT so any legacy overlay closes too).
  useEffect(() => {
    const onOpenSettings = (e: Event) => {
      const tab = (e as CustomEvent<{ tab?: string }>).detail?.tab;
      setSettingsTab(tab);
      openOverlay('settings');
    };
    window.addEventListener(OPEN_SETTINGS_EVENT, onOpenSettings);
    return () => window.removeEventListener(OPEN_SETTINGS_EVENT, onOpenSettings);
  }, [openOverlay, setSettingsTab]);

  // A Need You row about a Bot, a draft card or a swarmai:// link (OPEN_BOT_EVENT): Bots on
  // that Bot, page and item, the same way
  useEffect(() => {
    const onOpenBot = (e: Event) => {
      const d = (e as CustomEvent<BotsTarget>).detail;
      if (!d?.bot) return;
      setBotsTarget({ bot: d.bot, tab: d.tab, item: d.item, thread: d.thread });
      openOverlay('bots');
    };
    window.addEventListener(OPEN_BOT_EVENT, onOpenBot);
    return () => window.removeEventListener(OPEN_BOT_EVENT, onOpenBot);
  }, [openOverlay, setBotsTarget]);

  // A swarmai:// link clicked outside the app (design 2026-12-01-bots-entry-closeout §5.2):
  // the desktop shell keeps it until the handler takes it. The handler loads on demand
  // (its parser too), so the first bundle carries one dynamic import.
  useEffect(() => {
    if (!isDesktop()) return undefined;
    let stop: (() => void) | undefined;
    let gone = false;
    void import('../common/deepLinkHandler')
      .then((m) => m.startDeepLinks(openBotTarget))
      .then((unlisten) => { if (gone) unlisten(); else stop = unlisten; })
      .catch((err) => { console.warn('[deep-link] the handler did not start', (err as Error)?.name ?? 'error'); });
    return () => { gone = true; stop?.(); };
  }, []);

  // Integrated terminal: global Ctrl/Cmd-` toggle (AC5). The panel is now always
  // mounted and self-hides on panelOpen, so this scope no longer needs the
  // panelOpen flag for a conditional render — only the toggle + cwd-open.
  const { togglePanel: toggleTerminal, openTerminal } = useTerminal();
  useTerminalHotkey(toggleTerminal);

  // Explorer right-click "Open terminal here" → that folder becomes this chat tab's
  // terminal location and a shell opens there (AC3). Bridged via a window event
  // (same idiom as attach/ask).
  useEffect(() => {
    const onOpenTerminal = (e: Event) => {
      const detail = (e as CustomEvent<{ path?: string }>).detail;
      if (!detail?.path) return;
      terminalLocation.choose({ kind: 'custom', path: detail.path });
      openTerminal({ cwd: keyOfCwd(detail.path) });
    };
    window.addEventListener(EXPLORER_OPEN_TERMINAL, onOpenTerminal);
    return () => window.removeEventListener(EXPLORER_OPEN_TERMINAL, onOpenTerminal);
  }, [openTerminal]);

  // The one-click sign-in (credential banner, account page): stores/terminalRun.
  useEffect(() => {
    const onRun = (e: Event) => {
      const detail = (e as CustomEvent<{ command?: string; title?: string }>).detail;
      if (!detail?.command) return;
      openShellWithCommand(openTerminal, detail.command, detail.title);
    };
    window.addEventListener(TERMINAL_RUN_EVENT, onRun);
    return () => window.removeEventListener(TERMINAL_RUN_EVENT, onRun);
  }, [openTerminal]);


  // NOTE (Canvas moved to ChatPage, 2026-08-02, bugs 2+3): the Canvas
  // (FileViewerPanel) + its per-tab state + auto-surface + the swarm:open-file
  // listener + the agent's send-time Canvas snapshot (getCanvasSnapshotFor) now
  // live in ChatPage via useCanvasHost — so Canvas
  // renders BELOW the tab bar and remembers state per tab. ThreeColumnLayout no
  // longer owns any Canvas panel state. The explorer's file double-click now
  // dispatches `swarm:open-file` (handled by ChatPage's useCanvasHost), the same
  // path chat clicks use — one open path, no duplicate listener (Gate-1 Risk 1).

  // Swarm workspace warning state - Requirement 4.3
  const [swarmWarning, setSwarmWarning] = useState<{
    isOpen: boolean;
    pendingFile: FileTreeItem | null;
  }>({ isOpen: false, pendingFile: null });

  // Ref for file open routing — assigned after handleFileDoubleClick is defined below
  const handleFileDoubleClickRef = useRef<(file: FileTreeItem, autoDiff?: boolean) => Promise<void>>(null!);


  // Handle file double-click (explorer) — now dispatches swarm:open-file, the
  // SAME event chat file-clicks use, so ChatPage's useCanvasHost is the ONE
  // open-file path (no duplicate listener — Gate-1 Risk 1). The resolve step
  // moved into useCanvasHost. Swarm-workspace files still go through the warning.
  const handleFileDoubleClick = useCallback(async (file: FileTreeItem, autoDiff?: boolean) => {
    if (file.isSwarmWorkspace) {
      setSwarmWarning({ isOpen: true, pendingFile: file });
      return;
    }
    document.dispatchEvent(new CustomEvent('swarm:open-file', {
      detail: { path: file.path, autoDiff: autoDiff || undefined, gitStatus: file.gitStatus, workspaceId: file.workspaceId },
    }));
  }, []);

  // Assign ref now that handleFileDoubleClick is defined
  handleFileDoubleClickRef.current = handleFileDoubleClick;

  // Keyboard shortcut: Cmd+O (open file dialog). (Cmd+Shift+P copy-active-path
  // was removed with the Canvas move — the active file now lives in ChatPage's
  // useCanvasHost, not here; re-add via a canvas API if the shortcut is wanted.)
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      const isMeta = e.metaKey || e.ctrlKey;
      if (isMeta && e.key === 'o' && !e.shiftKey) {
        e.preventDefault();
        document.dispatchEvent(new CustomEvent('swarm:open-file-dialog'));
      }
    };
    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, []);

  // Handle Swarm workspace warning confirmation — dispatch swarm:open-file so the
  // ChatPage Canvas opens it (same one path).
  const handleSwarmWarningConfirm = useCallback(async () => {
    if (swarmWarning.pendingFile) {
      document.dispatchEvent(new CustomEvent('swarm:open-file', {
        detail: { path: swarmWarning.pendingFile.path, gitStatus: swarmWarning.pendingFile.gitStatus, workspaceId: swarmWarning.pendingFile.workspaceId },
      }));
    }
    setSwarmWarning({ isOpen: false, pendingFile: null });
  }, [swarmWarning.pendingFile]);

  const handleSwarmWarningCancel = useCallback(() => {
    setSwarmWarning({ isOpen: false, pendingFile: null });
  }, []);

  return (
    <div className="flex flex-col h-full overflow-hidden bg-[var(--color-bg-chrome)]">
      <>

        {/* Each strip of the layout has its own ErrorBoundary (variant "region"): one that
            throws while rendering shows one line where it was, and the rest of the app
            keeps working (a render error used to reach the app-level boundary). */}
        {/* Top bar -- session context, draggable */}
        <ErrorBoundary variant="region"><TopBar onOpenUsage={() => openOverlay('usage')} /></ErrorBoundary>

        {/* Main layout below top bar — min-h-0 overrides flex auto-min-height
            (which uses intrinsic content size and prevents shrinking). Without this,
            AutoSizer can't get a resolved height from the flex algorithm. */}
        <div className="relative flex flex-1 overflow-hidden min-h-0">
          {/* The light that ties the nav, the tabs and the open page to the Swarm key. It
              draws from where they are; nothing is lost if it fails. */}
          <ErrorBoundary fallback={null}><SwarmFlow /></ErrorBoundary>
          <ErrorBoundary variant="region"><LeftNav /></ErrorBoundary>
          {/* Canvas (FileViewerPanel) moved INTO ChatPage (below ChatHeader) so
              it belongs to the current tab — see ChatPage's useCanvasHost. It is
              NO LONGER a layout-level sibling here. */}
          {/* The terminal stands under the chat or the page, never under the nav: opening it
              must not move the keys of the nav. */}
          <div className="flex min-w-0 flex-1 flex-col">
            <MainChatPanel>{children}</MainChatPanel>
        {/* Integrated terminal panel — flex sibling BELOW chat, ABOVE the status
            bar (Gate-1 C3: shrinks chat by its height, never overlays). ALWAYS
            mounted; it self-hides via display:none when collapsed (see
            TerminalPanel's own panelOpen style). Mounted-not-conditional so
            collapse/reopen preserves xterm scrollback + live PTYs instead of
            unmount → term.dispose() → history loss. The Ctrl/Cmd-` hotkey / ▾
            button flip panelOpen, which drives the self-hide. */}
            <ErrorBoundary variant="region"><TerminalPanel /></ErrorBoundary>
          </div>
        </div>

        {/* SwarmWS lives in the OverlayHost registry (overlaySurfaces.tsx). Its
            ExplorerProvider is mounted by the Outputs page's view by folder, so the tree
            is fetched only while that view is open (no app-wide poll). */}

        {/* Bottom status bar */}
        <ErrorBoundary variant="region"><BottomBar composer={activeOverlay === null} /></ErrorBoundary>
      </>

      {/* Swarm Workspace Warning Dialog */}
      <SwarmWorkspaceWarningDialog
        isOpen={swarmWarning.isOpen}
        action="edit"
        fileName={swarmWarning.pendingFile?.name}
        onConfirm={handleSwarmWarningConfirm}
        onCancel={handleSwarmWarningCancel}
      />

    </div>
  );
}

// Main component that wraps with LayoutProvider
export default function ThreeColumnLayout({ children }: ThreeColumnLayoutProps) {
  return (
    <LayoutProvider>
      <OverlayProvider>
        <TerminalProvider>
          <ThreeColumnLayoutInner>{children}</ThreeColumnLayoutInner>
        </TerminalProvider>
      </OverlayProvider>
    </LayoutProvider>
  );
}

// Export sub-components for potential reuse
export { TopBar, MainChatPanel };
export { MIN_MAIN_CHAT_PANEL_WIDTH };
