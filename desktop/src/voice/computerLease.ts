/**
 * The `computer_lease` event (design docs/design/2026-12-18-computer-use.md §3.1): the backend's
 * computer-use tool layer borrows the foreground to operate an app and says so on the session's
 * event stream — `{state: "active", app, session_id}` when it starts, `{state: "ended"}` when it
 * gives the foreground back. Every session's turn events reach this window through the session
 * events hub (services/sessionEvents), whichever tab (or none) shows the session.
 *
 * @module voice/computerLease
 */

export interface ComputerLeaseEvent {
  state: 'active' | 'ended';
  /** the app being operated (an `ended` event may not name it) */
  app: string | null;
  /** the session whose tool call holds the lease: the event's own `session_id`, else the
   *  session whose stream carried it */
  sessionId: string | null;
}

function str(v: unknown): string | null {
  return typeof v === 'string' && v.trim() ? v.trim() : null;
}

/** The lease event in `ev`, or null when `ev` is not one. */
export function parseComputerLease(ev: unknown): ComputerLeaseEvent | null {
  if (!ev || typeof ev !== 'object') return null;
  const e = ev as Record<string, unknown>;
  if (e.type !== 'computer_lease') return null;
  const state = e.state;
  if (state !== 'active' && state !== 'ended') return null;
  return {
    state,
    app: str(e.app),
    sessionId: str(e.session_id) ?? str(e.sessionId),
  };
}
