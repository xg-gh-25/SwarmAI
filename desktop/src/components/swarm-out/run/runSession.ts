/**
 * What a run's page has to know of the right side of Swarm Out, given by ChatPage: which Hive
 * session is open there, and the ways it changes. Without a provider (a pop-up, a test) nothing
 * is open there.
 *
 * ``useRunOfSession``: whenever a Hive session comes to the right (from a card in a chat, the
 * Canvas, a restart), the page at the left becomes its run's; a session whose run is not listed
 * leaves the list there.
 *
 * @exports RunSession, RunSessionContext, NO_SESSION, useRunOfSession, leaveForSession
 */
import { createContext, useEffect, useRef } from 'react';
import { readRuns, useSharedRuns } from '../runsPoll';
import { closeRunPage, leaveRunPage, openRunPage, readRunPage } from './openRunPage';

export interface RunSession {
  /** the Hive session at the right, null while the dispatch chat is there */
  sid: string | null;
  /** its message box holds words or files not sent */
  holdsDraft: () => boolean;
  /** back to the dispatch chat */
  leave: () => void;
  /** open a file (the detail of ``swarm:open-file``) in Swarm Out's own Canvas */
  showFile: (detail: Record<string, unknown>) => void;
  /** close the file at the right. False: none was open */
  closeFile: () => boolean;
}

export const NO_SESSION: RunSession = { sid: null, holdsDraft: () => false, leave: () => {}, showFile: () => {}, closeFile: () => false };
export const RunSessionContext = createContext<RunSession>(NO_SESSION);

const runOf = (sid: string) => readRuns().data?.runs.find((r) => r.session_id === sid);

export function useRunOfSession(sid: string | null): void {
  const { data } = useSharedRuns(sid !== null);
  // once per session: what the person opens afterwards stays
  const seen = useRef<{ sid: string; found: boolean } | null>(null);
  useEffect(() => {
    if (!sid) { seen.current = null; return; }
    if (!data || (seen.current?.sid === sid && seen.current.found)) return;
    const run = data.runs.find((r) => r.session_id === sid);
    const first = seen.current?.sid !== sid;
    seen.current = { sid, found: !!run };
    if (run) { if (first || !readRunPage().open) openRunPage(run.dispatch_id); } else if (first) closeRunPage();
  }, [sid, data]);
}

/** Bring *sid* to the right (``go``): asked first when the page of another run holds words not
 *  sent, because that page goes with it. */
export function leaveForSession(sid: string, go: () => void): void {
  const open = readRunPage().open;
  if (!open || runOf(sid)?.dispatch_id === open.id) go(); else leaveRunPage(go);
}
