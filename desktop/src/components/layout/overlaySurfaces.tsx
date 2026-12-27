/**
 * overlaySurfaces — registers each fullscreen surface with the overlayRegistry
 * (OverlayHost subsystem, design 2026-08-04). Importing this module for its side
 * effect (done once by ThreeColumnLayout) populates the registry before OverlayHost
 * first reads it.
 *
 * M2 registers ONE pilot — brain-hub — to prove the host end-to-end (live zoom
 * verify). M3 adds the remaining non-workbench surfaces; M4 adds the workbench four
 * via OverlayShell. Each entry is pure data + a content render fn; the host owns all
 * chrome/geometry.
 */
import { lazy, useEffect, useState } from 'react';
import { getOverlayCtxBridge, registerOverlay, type DispatchPrompt, type OverlayRenderCtx } from './overlayRegistry';
import WorkspaceOverlay from '../workspace-explorer/WorkspaceOverlay';
import { continueInSession } from './continueInSession';
import { OVERLAY_CHUNK } from './overlayChunks';
import { useLayout } from '../../contexts/LayoutContext';
import { useBrainsWithPinned } from '../../services/ddd';
import { useOverlay } from '../../contexts/OverlayContext';

// Every overlay's content is its own chunk (design left-nav-overlay-single-source.md
// S4; the G2 split of run_06c49540 did three). Each lazy component below is built on
// overlayChunks' one import for that id, which the nav also calls on hover, so a
// hovered item's code is loaded before the click. OverlayHost wraps spec.render(ctx)
// in the <Suspense> a lazy component needs. (Measured 2026-10-23: index chunk
// 3,975 kB before this, see the design doc §12 for after.)
const NewBrainContent = lazy(() => OVERLAY_CHUNK['new-brain']().then((m) => ({ default: m.NewBrainContent })));
const ChatsPage = lazy(() => OVERLAY_CHUNK.history().then((m) => ({ default: m.ChatsPage })));
const ArtifactsContent = lazy(() => OVERLAY_CHUNK.artifacts().then((m) => ({ default: m.ArtifactsContent })));
const NeedsPage = lazy(() => OVERLAY_CHUNK['needs-you']().then((m) => ({ default: m.NeedsPage })));
const BotsContent = lazy(() => OVERLAY_CHUNK.bots().then((m) => ({ default: m.BotsContent })));
const CapabilitiesContent = lazy(() => OVERLAY_CHUNK.capabilities().then((m) => ({ default: m.CapabilitiesContent })));
const PollinateContent = lazy(() => OVERLAY_CHUNK.pollinate().then((m) => ({ default: m.PollinateContent })));
const UsageContent = lazy(() => OVERLAY_CHUNK.usage().then((m) => ({ default: m.UsageContent })));
const BrainPage = lazy(() => OVERLAY_CHUNK['brain-hub']().then((m) => ({ default: m.BrainPage })));
const SettingsPage = lazy(() => OVERLAY_CHUNK.settings());
const EvalOverlay = lazy(() => OVERLAY_CHUNK.eval());

// The place a surface is in, its title and its tab live in navTable, not here: each entry
// below is only an id + its content.

/** Settings surface content — reads the deep-link tab from LayoutContext (settingsTab
 *  is still LayoutContext state: it's set by nav sub-cards / Capabilities / the
 *  swarm:open-settings deep-link before openOverlay('settings')). OverlayHost renders
 *  inside LayoutProvider, so this hook is valid. */
function SettingsSurface() {
  const { settingsTab } = useLayout();
  return <SettingsPage initialTab={settingsTab} />;
}

/** Bots surface content — takes the Bot, page and item to open from LayoutContext
 *  (botsTarget, set by the swarm:open-bot event before openOverlay('bots')) and clears it,
 *  so the next open from the nav starts on the Inbox Bot again. A target that comes while
 *  Bots is already open (a swarmai:// link clicked again) is taken too: each one is a new
 *  object, which BotsContent follows. */
export function BotsSurface(props: { close: () => void; onDispatch?: DispatchPrompt; startOn?: 'jobs' }) {
  const { botsTarget, setBotsTarget } = useLayout();
  const [target, setTarget] = useState(botsTarget);
  useEffect(() => {
    if (!botsTarget) return;
    setTarget(botsTarget);
    setBotsTarget(undefined);
  }, [botsTarget, setBotsTarget]);
  return <BotsContent {...props} target={target} />;
}

// ── Brain ("what does Swarm know", places/brain/BrainPage) ───────────────────────────
// One page for five ids: each says which of its views is opened. What every reply carries,
// the library and "is it getting better" are views of it, not pages.
for (const id of ['brain-hub', 'context', 'library', 'learning', 'health'] as const) {
  registerOverlay({
    id,
    page: 'brain',
    render: ({ close, dispatchPrompt }) => <BrainPage id={id} close={close} onDispatch={dispatchPrompt} />,
  });
}

// ── swarmws (Workspace) ───────────────────────────────────────────────────────────────
// WorkspaceOverlay (design workspace-working-location.md v5): SwarmWS + declared local
// repos, each standalone. It mounts its own ExplorerProvider, so nothing is fetched
// until the overlay opens. A file opens beside the page (places/PageCanvas).
registerOverlay({
  id: 'swarmws',
  render: () => (
    <div className="flex-1 overflow-hidden" data-testid="swarmws-overlay">
      <WorkspaceOverlay />
    </div>
  ),
});

// ── new-brain (grow a new brain launcher) ────────────────────────────────────────────
// Needs ctx.dispatchPrompt (ChatPage-owned, via the bridge) to land the manifest in a
// chat tab. Fresh birth per open is automatic now (host mounts fresh each open).
registerOverlay({
  id: 'new-brain',
  render: ({ close, dispatchPrompt }) => (
    <NewBrainWithNames close={close} onDispatch={dispatchPrompt ?? (() => false)} />
  ),
});

/** New Brain needs the existing Brain names to refuse a duplicate before dispatch;
 *  it reads the same cached list the Brain page uses (no extra fetch when warm). */
function NewBrainWithNames({ close, onDispatch }: {
  close: () => void; onDispatch: (prompt: string, opts?: { autoSend?: boolean }) => boolean;
}) {
  const { data } = useBrainsWithPinned();
  return <NewBrainContent onDispatch={onDispatch} close={close} existingNames={(data?.brains ?? []).map((b) => b.name)} />;
}

// ── history (All Chats: places/chats) ─────────────────────────────────────────────────────────
// DATA-REACTIVE + agent-scoped: self-fetches sessions/agents from the shared query
// cache (stays reactive); takes only handlers + agent scope via the ctx bridge.
registerOverlay({
  id: 'history',
  // read at the click: a file kept beside the page outlives the render it was opened in
  render: ({ close, agentId }) => (
    <ChatsPage
      agentId={agentId ?? null}
      onResume={(s) => getOverlayCtxBridge().resumeSession?.(s) ?? false}
      onDeleteSession={(s) => getOverlayCtxBridge().deleteSession?.(s)}
      close={close}
    />
  ),
});

// ── artifacts (product gallery) ─────────────────────────────────────────────────────────
// History's twin: browses the workspace PRODUCT registry (GET /artifacts/products →
// products.json, Artifacts B′ Run 2) instead of past conversations — a ROLE-grouped gallery
// (Deliverables card grid primary; Knowledge/Pipeline/Activity collapsible below), so a
// gitignored deck the old git-log view could not see now surfaces. Pure SELECTOR — a row
// click dispatches swarm:open-file (→ current-tab Canvas) then closes; no preview pane
// (Canvas is the sole file viewer). width:'l' (was 'm') — the deliverables card grid needs
// the horizontal room a single-column list did not.
registerOverlay({
  id: 'artifacts',
  render: ({ close, dispatchPrompt, resumeSession }) => (
    <ArtifactsContent close={close} onDispatch={(p) => dispatchPrompt?.(p) ?? false} resumeSession={resumeSession} />
  ),
});

// ── WORKBENCH FOUR (M4) ───────────────────────────────────────────────────────────────
// The D3 "mirror" overlays, migrated off useExclusiveOverlay+<Modal fullscreen> to the
// registry. Each keeps its own views/board/drawer/forms; the shared frame (toolbar +
// right-drawer + fmtTs) is overlayShell. All route writes through the ctx bridge:
//   • Jobs/Pipeline/Pollinate dispatch a chat prompt (dispatchPrompt).
// Fresh-mount-per-open (host) gives them fetch-on-mount + clean transient state.

// ── needs-you, todo: one page (docs/design/2026-12-27-places.md, Needs You) ───────────
// What only the person can decide (GET /attention), and their own list beside it; `todo`
// opens it at the list. Most items are decided on the page, by each source's person-only
// route; the others go to a chat (dispatchPrompt). A ToDo is handed to Swarm (dispatchTodo)
// or into a chat (dispatchTodoToTab).
for (const id of ['needs-you', 'todo'] as const) {
  registerOverlay({ id, page: 'needs-you', render: (ctx) => <NeedsSurface at={id} ctx={ctx} /> });
}

function NeedsSurface({ at, ctx }: { at: 'needs-you' | 'todo'; ctx: OverlayRenderCtx }) {
  const { openOverlay } = useOverlay();
  return <NeedsPage at={at} {...ctx} openBots={() => openOverlay('bots')} />;
}

// ── bots (design docs/design/2026-11-27-bots.md §9, 2026-12-01-bots-entry.md §5, §5A) —
// each Bot's pages in the left list (Work / Weekly report / Settings); the Inbox Bot's are the Inbox lanes
// (the person's messages from every channel, triaged into lanes, with a draft to send).
// Work-zone card, first. NOT in ALL_SHOW_EVENTS: an agent has no reason to open it for the
// person. dispatchPrompt carries an Inbox item into chat as fenced external data
// (components/inbox/chatPrompt).
registerOverlay({
  id: 'bots',
  render: ({ close, dispatchPrompt }) => (
    // no chat to put a prompt in (the bridge is not mounted): undefined, and the Add
    // page's "build one in chat" says to open a chat first
    <BotsSurface close={close} onDispatch={dispatchPrompt} />
  ),
});

// jobs: the scheduled jobs are a page of the Bots place; this id opens it there
registerOverlay({
  id: 'jobs',
  render: ({ close, dispatchPrompt }) => <BotsSurface close={close} onDispatch={dispatchPrompt} startOn="jobs" />,
});

registerOverlay({
  id: 'pollinate',
  // Open session on a work goes back to the chat that is changing it, as Pipeline's does
  render: ({ close, dispatchPrompt, resumeSession }) => (
    <PollinateContent onDispatch={dispatchPrompt ?? (() => false)} close={close}
                      onContinue={(sessionId, prompt) => continueInSession(sessionId, prompt, resumeSession)} />
  ),
});

// ── capabilities ("what your AI can do") — Work zone (run_b5d98151) ───────────────────
// Promotes Capabilities from a Settings tab to a first-class user-facing domain. Skills
// (browse by category + heroes) | Connections (status-first MCP). Agent-openable
// (swarm:show-capabilities). dispatchPrompt lands the "teach a new skill" chat flow.
registerOverlay({
  id: 'capabilities',
  render: ({ close, dispatchPrompt }) => (
    <CapabilitiesContent onDispatch={dispatchPrompt ?? (() => false)} close={close} />
  ),
});

// ── SYSTEM MODALS folded into the host (M3-tail) ──────────────────────────────────────
// Settings + OS Eval were the LAST fullscreen surfaces on the legacy useLayout.activeModal
// + Modal-fullscreen path (chatAreaBounds/navSource geometry — the D5 disease). Folding
// them here makes activeOverlay the SOLE fullscreen authority, unblocking M5's deletion of
// the legacy trio. settingsTab stays LayoutContext state (the deep-link contract);
// The Eval overlay shows its own header, so no dynamic title needed here.

registerOverlay({
  id: 'settings',
  render: () => <SettingsSurface />,
});

registerOverlay({
  id: 'eval',
  render: ({ close, dispatchPrompt, resumeSession }) => (
    <EvalOverlay close={close} dispatchPrompt={dispatchPrompt} resumeSession={resumeSession} />
  ),
});

// ── usage — the usage view; nav card + the top bar's token figures ─────────────────────
registerOverlay({
  id: 'usage',
  render: ({ close, resumeSession }) => (
    <div className="flex-1 overflow-hidden" data-testid="usage-overlay">
      <UsageContent close={close} resumeSession={resumeSession} />
    </div>
  ),
});
