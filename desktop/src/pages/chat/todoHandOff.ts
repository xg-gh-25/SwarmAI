/**
 * todoHandOff — a dispatched ToDo goes to the dispatch conductor.
 *
 * The person dispatches a ToDo with one action and never chooses where it runs: the
 * work packet goes, as one message, into the Swarm Out session (backend
 * core/todo_handoff, `POST /todos/{id}/hand-off`). That session's agent decides where
 * the work runs, follows it and reports the result on the ToDo. No chat tab has to be
 * free or active, and the Needs You page stays open, so several ToDos go out in a row.
 *
 * Only when the Swarm Out tab has no session yet (just after "New session": its first
 * message starts one) is there no conductor to hand to: `handOffTodo` returns null and
 * the caller puts `conductorDraft` into the Swarm Out tab's input for the person to send
 * (ChatPage handleDispatchTodo). Still no other tab is needed.
 *
 * @exports handOffTodo, conductorDraft, HandOffDeps
 */
import type { ToDo } from '../../types/todo';

export interface HandOffDeps {
  /** `todosService.handOff`: resolves once the conductor's session took the message
   *  (`queued`: behind a turn of that session that is still running). */
  handOff: (todoId: string, sessionId: string, packet: string) => Promise<{ queued: boolean }>;
  /** The packet the ToDo carries (ChatPage `buildDispatchPrompt`). */
  packet: (todo: ToDo) => string;
  /** The hand-off was taken: tell the person and refresh the ToDo list. */
  done: (queued: boolean) => void;
  /** It was not taken: tell the person; the ToDo is left as it was (`already`: it is
   *  Swarm Out's already, the backend's 409: retreat it to send it again). */
  failed: (already: boolean) => void;
  /** ToDo ids whose hand-off is in flight: a second click while one is sending does
   *  not send the packet twice. */
  inFlight: Set<string>;
}

/** Hand *todo* to the conductor in *conductorSessionId*. Returns null when there is no
 *  conductor session (the caller lands it in a tab), otherwise false: nothing landed in
 *  a tab, so the overlay stays open (the outcome arrives through `done` / `failed`). */
export function handOffTodo(todo: ToDo, conductorSessionId: string | undefined,
                            deps: HandOffDeps): false | null {
  if (!conductorSessionId) return null;
  if (deps.inFlight.has(todo.id)) return false;
  deps.inFlight.add(todo.id);
  void deps.handOff(todo.id, conductorSessionId, deps.packet(todo))
    .then((r) => deps.done(r.queued === true),
      (e: { response?: { status?: number } }) => deps.failed(e?.response?.status === 409))
    .finally(() => deps.inFlight.delete(todo.id));
  return false;
}

/** The text the person sends from the Swarm Out tab when it has no session yet: the
 *  same request the backend's hand-off makes (core/todo_handoff.conductor_text), then
 *  the packet, which the person reads before sending (so it is not fenced). */
export function conductorDraft(todo: ToDo, packet: string): string {
  return `Dispatched ToDo ${todo.id}: the person asked for this ToDo to be solved end to end `
    + `and its result reported on it (s_swarm-out, "A dispatched ToDo").\n\n${packet}`;
}
