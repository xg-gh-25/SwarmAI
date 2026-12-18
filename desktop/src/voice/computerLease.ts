/**
 * The `computer_lease` event (design docs/design/2026-12-18-computer-use.md §3.1): the backend's
 * computer-use tool layer borrows the foreground to operate an app and says so on the session's
 * event stream — `{state: "active", app, session_id}` when it starts, `{state: "ended"}` when it
 * gives the foreground back. Every session's turn events reach this window through the session
 * events hub (services/sessionEvents), whichever tab (or none) shows the session.
 *
 * The design names "the existing SSE / ui_command channel" as the carrier, so both forms are read:
 * an event of type `computer_lease`, or a `ui_command` whose `cmd` is `computer_lease` (fields at
 * the top level or under `target`). Nothing else is a lease event.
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
  let body: Record<string, unknown> | null = null;
  if (e.type === 'computer_lease') {
    body = e;
  } else if (e.type === 'ui_command' && e.cmd === 'computer_lease') {
    const target = e.target;
    body = target && typeof target === 'object' && 'state' in (target as object)
      ? (target as Record<string, unknown>)
      : e;
  }
  if (!body) return null;
  const state = body.state;
  if (state !== 'active' && state !== 'ended') return null;
  return {
    state,
    app: str(body.app),
    sessionId: str(body.session_id) ?? str(body.sessionId) ?? str(e.sessionId),
  };
}
