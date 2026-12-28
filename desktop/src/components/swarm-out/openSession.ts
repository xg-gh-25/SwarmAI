/**
 * Opens a run's Hive session at the right of Swarm Out, beside the run's page
 * (ChatPage.openHiveSession: the Hive tab of
 * docs/design/2026-10-29-swarm-out-hive-session-tab.md §4). Provided by
 * SwarmOutDashboard; null outside ChatPage, where run titles stay plain text.
 *
 * @exports OpenSessionContext, PanelHiddenContext, useOpenRun
 */
import { createContext, useContext } from 'react';
import { isRemoteId } from '../../services/remoteSession';
import type { SwarmOutRun } from '../../services/swarmOut';
import { runWhere } from './where';

/** ``readOnly``: the run is accepted: its session can be read, nothing sent to it
 *  (the Host proxy refuses writes; a line stands there instead of the input). */
export type OpenSession = (sessionId: string, title: string, readOnly?: boolean) => void;

export const OpenSessionContext = createContext<OpenSession | null>(null);

/** True while the Swarm Out panel is not on screen (another tab is active): a run's big
 *  card, drawn above the page, closes then (SwarmOutDashboard provides it). Its page stays, and reads nothing then. */
export const PanelHiddenContext = createContext(false);

/** Opens a run's Hive session beside its page, or null when there is none this Host
 *  knows, or the run's commands do not include opening it (a closed run:
 *  backend core/swarm_out_settle; design 2026-10-31-swarm-out-run-review §3.4). The tab
 *  is titled run first, then its Hive: a narrow tab still shows which run it is, and
 *  the whole title is on its hover. */
export function useOpenRun(r: SwarmOutRun): (() => void) | null {
  const open = useContext(OpenSessionContext);
  const sid = r.session_id;
  if (!open || !isRemoteId(sid) || r.session_unknown) return null;
  const action = r.actions ? r.actions.find((a) => a.key === 'open_session') : { key: 'open_session', variant: undefined };
  if (!action) return null;
  const readOnly = action.variant === 'read_only';
  return () => open(sid, `${r.title} · ${runWhere(r, null).name}`, readOnly);
}
