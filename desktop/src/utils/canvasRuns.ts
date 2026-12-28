/**
 * A chat tab's Canvas and its Hive Runs (the runs that tab's session answers for; design
 * "the runs this session dispatched, visible in the dispatching tab" r2 §3).
 *
 * - ``openCanvasRuns``: open it there. A user action only (the tab's runs mark, a dispatch
 *   card's "View in Canvas"); the agent has no command for it. useCanvasHost handles the
 *   event: the landing tab's Canvas opens unfolded on Runs, for the session given (the tab's
 *   own when absent). Without a tab id it lands on the active tab, which is the tab the click
 *   happened in.
 * - ``useCanvasRunsShown``: whether that Canvas shows them now, so what is in the chat does
 *   not draw the same list again. useCanvasHost says it from its own state
 *   (``publishCanvasRuns``), per tab: open, not folded to the strip, on Runs. A window where
 *   the Canvas takes the chat's place counts as shown.
 *
 * @exports OPEN_CANVAS_RUNS_EVENT, OpenCanvasRunsDetail, openCanvasRuns, publishCanvasRuns,
 *   useCanvasRunsShown
 */
import { useSyncExternalStore } from 'react';

export const OPEN_CANVAS_RUNS_EVENT = 'swarm:open-canvas-runs';

export interface OpenCanvasRunsDetail {
  tabId?: string;
  sessionId?: string;
}

export function openCanvasRuns(detail: OpenCanvasRunsDetail = {}): void {
  window.dispatchEvent(new CustomEvent<OpenCanvasRunsDetail>(OPEN_CANVAS_RUNS_EVENT, { detail }));
}

/** chat tab -> the session whose runs its Canvas shows */
const shownIn = new Map<string, string>();
const readers = new Set<() => void>();
const subscribe = (f: () => void) => { readers.add(f); return () => { readers.delete(f); }; };

/** The Canvas host's: the session whose runs the tab's Canvas shows, null when it shows none. */
export function publishCanvasRuns(tabId: string, sessionId: string | null): void {
  if ((shownIn.get(tabId) ?? null) === sessionId) return;
  if (sessionId) shownIn.set(tabId, sessionId); else shownIn.delete(tabId);
  readers.forEach((f) => f());
}

/** Whether the Canvas of chat tab *tabId* shows the runs of session *sessionId* now. */
export function useCanvasRunsShown(tabId: string | undefined, sessionId: string | undefined): boolean {
  return useSyncExternalStore(subscribe, () => !!tabId && !!sessionId && shownIn.get(tabId) === sessionId);
}
