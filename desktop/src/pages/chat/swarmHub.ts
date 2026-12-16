/**
 * swarmHub — the Swarm Out tab takes the session the backend started for it.
 *
 * The backend sends Swarm's own Needs You items into the Swarm Out session by itself
 * (backend core/attention_auto, core/swarm_hub). It names that session from the tab
 * (open_tabs.json); when the tab has none yet (a fresh install, or just after New
 * session), it starts one and records it as waiting to be shown. This module is the
 * tab's side: while the tab has no session, it asks the backend for the waiting one
 * (`GET /swarm-out/hub`), claims it (`POST /swarm-out/hub/adopt`) and binds the tab to it,
 * so its turns, approvals and questions show live there.
 *
 * Never while the tab has a session, a turn streaming, or a question or confirmation
 * waiting (a tab mid-way is never moved to another session).
 *
 * @exports hubToAdopt, adoptSwarmHub, HUB_POLL_MS, HubTab, HubDeps
 */

/** How often the tab asks while it has no session. */
export const HUB_POLL_MS = 30_000;

export interface HubTab {
  sessionId?: string;
  isStreaming?: boolean;
  pendingQuestion?: unknown;
  pendingPermissionRequestId?: string | null;
}

/** The session the tab should take: the backend's waiting one, when the tab can take it
 *  now; else null. */
export function hubToAdopt(tab: HubTab | undefined, hubSessionId: string | null): string | null {
  if (!tab || !hubSessionId) return null;
  if (tab.sessionId || tab.isStreaming || tab.pendingQuestion || tab.pendingPermissionRequestId) return null;
  return hubSessionId;
}

export interface HubDeps {
  getTab: () => HubTab | undefined;
  hub: () => Promise<{ sessionId: string | null }>;
  adopt: (sessionId: string) => Promise<void>;
  /** Bind the Swarm Out tab to the session and load it. */
  bind: (sessionId: string) => void;
}

/** One look: returns the session adopted, or null (nothing waiting, the tab cannot take
 *  it, or the backend refused or did not answer). The tab is checked again after the
 *  backend answers, since a turn may have started meanwhile. */
export async function adoptSwarmHub(d: HubDeps): Promise<string | null> {
  if (!hubToAdopt(d.getTab(), 'probe')) return null;
  let sid: string | null;
  try {
    sid = (await d.hub()).sessionId;
  } catch {
    return null;
  }
  if (!hubToAdopt(d.getTab(), sid)) return null;
  try {
    await d.adopt(sid!);
  } catch {
    return null;
  }
  if (!hubToAdopt(d.getTab(), sid)) return null;
  d.bind(sid!);
  return sid;
}
