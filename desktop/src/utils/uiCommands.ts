/**
 * uiCommands — the agent UI-action (ACT) dispatch bridge (proprioception Run 2).
 *
 * The agent calls a backend `ui_action` tool; the backend emits a `ui_command`
 * SSE event; useChatStreamingLifecycle consumes it and calls dispatchUiCommand,
 * which re-dispatches to the EXISTING swarm:* window handlers.
 *
 * SECURITY CRUX (Gate-1 BLOCK 1) — the frontend OWNS the mapping:
 * dispatchUiCommand derives the event name + target from THIS table, keyed by the
 * bare `cmd` id. It NEVER trusts a backend-supplied event/target field on the
 * wire. So even a buggy or compromised backend can only pick a cmd from this fixed
 * enum — it can never name an arbitrary `swarm:*` event (e.g. open-terminal-here,
 * inject-chat-input) or flip the target. Fail-closed: an unknown cmd dispatches
 * nothing.
 *
 * Backend counterpart: backend/core/ui_actions.py UI_COMMAND_ALLOWLIST. Run 2
 * scope = non-destructive, window-target nav/display only. Deliberately EXCLUDED:
 * open-file (the raw event, with no check of which chat may name a host path), toast /
 * nav-activate (no live listener), show-library (not in ALL_SHOW_EVENTS).
 *
 * DRIFT IS STRUCTURALLY IMPOSSIBLE ON THIS SIDE (the "shared list" fix): the
 * show-* portion of the table is DERIVED from ALL_SHOW_EVENTS — the LeftNav's
 * single source of truth for its overlay events. Add/rename/remove a nav card
 * (edit ALL_SHOW_EVENTS) and this table auto-follows; there is no hand-copied
 * list to fall out of sync. The backend (Python, can't import TS) is bound to
 * the same SSOT by a test (test_ui_actions.py::test_backend_allowlist_is_bound_to_leftnav_ssot).
 * The Canvas commands (open-canvas, open-canvas-file, fold-canvas, canvas-tab-*)
 * and back-to-chat are the ONLY hand-listed entries because they are NOT overlay
 * show-events — everything else rides the SSOT.
 */
import { ALL_SHOW_EVENTS, BACK_TO_CHAT_EVENT } from '../components/layout/useExclusiveOverlay';
import { goChats } from '../stores/mainPlaceStore';
import { isSwarmOutTab } from '../pages/chat/swarmOut';
import type { UiCommandResult } from './uiContext';
import { openOverlayAt } from './overlayTarget';

/** The Canvas commands whose outcome the agent sees next turn (canvas-proprioception
 *  §5). Their result is REPORTED here as an event and RECORDED only by useCanvasHost
 *  (the one writer of a tab's `commands`). */
export const CANVAS_RESULT_CMDS: ReadonlySet<string> = new Set([
  'open-canvas', 'open-canvas-file', 'fold-canvas', 'canvas-tab-artifacts', 'canvas-tab-changes',
]);
export const UI_COMMAND_RESULT_EVENT = 'swarm:ui-command-result';

export interface UiCommandResultDetail extends UiCommandResult {
  /** Per-dispatch id; a later report with the same id replaces the pending entry. */
  id: string;
  /** Origin tab (caller-captured, never wire-derived); absent = the active tab. */
  tabId?: string;
}

let resultSeq = 0;
function reportResult(d: UiCommandResultDetail): void {
  window.dispatchEvent(new CustomEvent(UI_COMMAND_RESULT_EVENT, { detail: d }));
}

type EventTarget_ = 'window' | 'document';

interface UiCommandEntry {
  event: string; // the swarm:* CustomEvent name to dispatch
  target: EventTarget_;
}

const SWARM_PREFIX = 'swarm:';

/** The security SSOT on the frontend. Bare cmd id → {event, target}.
 *  show-* entries are DERIVED from ALL_SHOW_EVENTS (strip the 'swarm:' prefix →
 *  bare cmd id, always window-target); the two non-overlay commands are explicit. */
export const UI_COMMAND_TABLE: Record<string, UiCommandEntry> = {
  // Explicit non-overlay commands (NOT in ALL_SHOW_EVENTS):
  'open-canvas': { event: 'swarm:open-canvas', target: 'window' },
  // open-canvas-file (run_c0550cc2): open a file in Canvas. The
  // ONLY path-carrying command — it rides the EXISTING document-target
  // swarm:open-file, so the file opens as by a click of the person's: read with their
  // own key, by the read route's rule (backend routers/workspace_api `_elsewhere`), and
  // read-only outside the workspace. document-target per useCanvasHost's
  // EVENT-TARGET CONTRACT (all open-file dispatchers listen on document).
  'open-canvas-file': { event: 'swarm:open-file', target: 'document' },
  // Canvas layout (canvas-proprioception §4): payload-less, the tab is part of the
  // command name. Handled by useCanvasHost on the ORIGIN tab.
  'fold-canvas': { event: 'swarm:canvas-fold', target: 'window' },
  'canvas-tab-artifacts': { event: 'swarm:canvas-tab-artifacts', target: 'window' },
  'canvas-tab-changes': { event: 'swarm:canvas-tab-changes', target: 'window' },
  'back-to-chat': { event: BACK_TO_CHAT_EVENT, target: 'window' },
  // Derived from the LeftNav SSOT — one entry per overlay, auto-synced:
  ...Object.fromEntries(
    ALL_SHOW_EVENTS.map((event) => [
      event.slice(SWARM_PREFIX.length),
      { event, target: 'window' as const },
    ]),
  ),
};

/**
 * Dispatch an agent-requested UI command by re-emitting the mapped swarm:* event.
 *
 * @param cmd the bare command id (from the ui_command SSE event's `cmd` field)
 * @returns true if dispatched, false if the cmd was not allowlisted (fail-closed).
 *
 * PAYLOAD POLICY (Gate-2 LOW): pure nav/display commands carry NO detail — the
 * `detail` would originate only from the SSE wire (a rogue/compromised backend),
 * and forwarding it to a handler that reads `event.detail` is an untrusted-input
 * sink for zero benefit. A payload is re-introduced ONLY per-cmd (PATH_CARRYING_CMDS
 * below): open-canvas-file forwards `{ path }` to swarm:open-file — a DATA path, not
 * an event/target (the routing is STILL derived from UI_COMMAND_TABLE, never the
 * wire); an absolute one only when the backend allowed this chat to send it, and what it
 * opens is the read route's to say. show-brain-hub forwards `{ brain }` (a project name,
 * checked against the project-name rule) so the agent can open the Brain it just
 * created. The security crux (backend can't pick the event/target) is unchanged.
 */
const PATH_CARRYING_CMDS = new Set(['open-canvas-file']);

// TAB_STAMPED_CMDS (run_10c51cac): commands that carry NO path but MUST land on the
// stream's ORIGIN tab, not whatever tab is active when the mid-stream event fires.
// These forward ONLY { tabId: originTabId } (caller-supplied, never wire-derived) so
// useCanvasHost patches the initiating tab. Distinct from PATH_CARRYING_CMDS because
// open-canvas has no path → the path-required gate would wrongly reject it. Without
// this, an agent open-canvas from a background tab opened the ACTIVE tab's Canvas
// (the sibling of the open-canvas-file bleed). Bare user-click dispatch (no
// originTabId) falls back to the active tab in useCanvasHost — unchanged.
const TAB_STAMPED_CMDS = new Set(['open-canvas', 'fold-canvas', 'canvas-tab-artifacts', 'canvas-tab-changes']);

// originTabId (run_48a29fc2): the FRONTEND-captured origin tab of the stream that
// emitted this ui_command (the caller passes _stampTab / capturedTabId — NEVER a
// value from the SSE wire). It rides swarm:open-file's detail.tabId so
// useCanvasHost lands the file on the tab that INITIATED the open, not whatever
// tab is active when the mid-stream event fires (the cross-tab bleed). Because it
// is caller-supplied (not wire-derived), it does NOT widen the untrusted-input
// surface the PAYLOAD POLICY above guards — the routing is still table-derived.
export function dispatchUiCommand(
  cmd: unknown,
  path?: unknown,
  originTabId?: string,
  allowAbs?: boolean,
  brain?: unknown,
): boolean {
  if (typeof cmd !== 'string' || !cmd) {
    console.warn('[ui_command] rejected non-string cmd:', cmd);
    return false;
  }
  const entry = UI_COMMAND_TABLE[cmd];
  // A Canvas command's outcome is reported (pending now; useCanvasHost settles it).
  // Its id rides the event detail as `cmdId` — caller-made, never wire-derived.
  const tracked = CANVAS_RESULT_CMDS.has(cmd);
  const cmdId = tracked ? `uic-${++resultSeq}` : '';
  const tabId = (typeof originTabId === 'string' && originTabId) ? originTabId : undefined;
  const ignore = (reason: string) => { if (tracked) reportResult({ id: cmdId, tabId, cmd, result: 'ignored', reason }); };
  if (!entry) {
    // Fail-closed: unknown / destructive / raw-injection cmd → dispatch nothing.
    console.warn(`[ui_command] rejected non-allowlisted cmd: ${cmd}`);
    return false;
  }
  // Swarm Out is no page: closing the open one would leave the person there. The agent of
  // Swarm Out's own conversation means the page only: it is where the person talks to it.
  if (cmd === 'back-to-chat' && !(tabId && isSwarmOutTab(tabId))) goChats();
  const targetObj = entry.target === 'document' ? document : window;
  if (PATH_CARRYING_CMDS.has(cmd)) {
    // A path-carrying command NEEDS a non-empty string path to be meaningful.
    if (typeof path !== 'string' || !path) {
      console.warn(`[ui_command] '${cmd}' needs a path — dispatching nothing`);
      ignore('no path given');
      return false;
    }
    // SECURITY (Gate-2 CRITICAL, run_c0550cc2 + run_cbaecb86) — defense in depth: the
    // agent channel is workspace-RELATIVE only, EXCEPT a genuine local-desktop owner
    // session where absolute paths are legitimate. The `path` arrives from the SSE
    // wire (untrusted per this module's crux), and the app reads what it names with the
    // person's own key, which opens any file of this computer. The BACKEND build_ui_command_event is the sole session-type
    // authority: it drops abs/`..` for any channel and, ONLY for local-desktop, admits
    // an absolute path and marks the event allowAbs=true.
    //   * `~` and `..` are rejected UNCONDITIONALLY here — a path is relative to the
    //     workspace or written out whole BY POLICY, independent of whether the backend can
    //     resolve the shape. (The backend FileViewer resolver DOES expand a leading `~`→$HOME
    //     for the HTTP read path; this channel still rejects it on purpose — a `~`/`..`
    //     has no legitimate session-type nuance here.) No wire flag can relax them.
    //   * a leading `/` (absolute) is relaxed ONLY when the backend authored
    //     allowAbs===true. This is the ONE dimension the frontend cannot decide alone
    //     (session-type is backend-only knowledge), so it defers to the backend flag
    //     for that single check while keeping the independent ~/`..` guard intact.
    if (path.startsWith('~') || path.includes('..')) {
      console.warn(`[ui_command] '${cmd}' rejected ~ or .. path`);
      ignore('write the path out: relative to the workspace, or absolute, without ~ or ..');
      return false;
    }
    if (path.startsWith('/') && allowAbs !== true) {
      console.warn(`[ui_command] '${cmd}' rejected absolute path (not a local-desktop owner session)`);
      ignore('absolute paths are not allowed in this session');
      return false;
    }
    // originTabId (a valid non-empty string) rides as detail.tabId so the file lands
    // on the initiating tab. Omitted when absent → handleOpenFile falls back to the
    // active tab (correct for the synchronous user-click path, which never stamps).
    // by: 'agent' (frontend-made, never wire-derived) lets the Canvas apply the
    // agent rules (§4: never replace unsaved edits, no prompt; layout waits for
    // the answer to finish). Other swarm:open-file senders are user clicks.
    const detail = {
      path,
      by: 'agent' as const,
      ...(tabId ? { tabId } : {}),
      ...(tracked ? { cmdId } : {}),
    };
    if (tracked) reportResult({ id: cmdId, tabId, cmd, result: 'pending' });
    targetObj.dispatchEvent(new CustomEvent(entry.event, { detail }));
    return true;
  }
  if (TAB_STAMPED_CMDS.has(cmd)) {
    // Carries ONLY the caller-supplied origin tab (never a wire value) so the
    // command lands on the INITIATING tab. Omitted when absent → useCanvasHost falls
    // back to the active tab (correct for the synchronous user-click path). No path,
    // so no workspace-relative filtering applies.
    const detail = { by: 'agent' as const, ...(tabId ? { tabId } : {}), ...(tracked ? { cmdId } : {}) };
    if (tracked) reportResult({ id: cmdId, tabId, cmd, result: 'pending' });
    targetObj.dispatchEvent(new CustomEvent(entry.event, { detail }));
    return true;
  }
  // show-brain-hub may name ONE Brain to open (a project name, checked again here;
  // the backend already dropped anything else). It only selects a Brain in the Hub.
  if (cmd === 'show-brain-hub' && typeof brain === 'string' && BRAIN_NAME_RE.test(brain)) {
    openOverlayAt('brain-hub', brain);
    return true;
  }
  // Pure-nav command: payload-less (a supplied path is ignored by design).
  targetObj.dispatchEvent(new CustomEvent(entry.event));
  return true;
}

/** A project name (create_project's rule). */
const BRAIN_NAME_RE = /^[a-zA-Z0-9][a-zA-Z0-9 _.-]{0,99}$/;
