/**
 * chatSends — what becomes of a chat message after Send, for whoever put something in it.
 *
 * The chat's send paths report here (pages/chat/turnControls, useChatStreamingLifecycle,
 * ChatPage's cancel); the Canvas's pending comments listen (services/canvasComments): a
 * comment is sent only once the message that carries it left. The chat itself never waits
 * for a listener, and a listener that throws breaks nothing in it.
 *
 * - `sending`: a request with this message opens (again, on a retry of the same message).
 * - `accepted`: the backend's receipt. `waiting`: it is queued behind a turn, or written into
 *   the running one and not read yet, so it can still be cancelled.
 * - `failed`: the request ended with no receipt ("Not sent · Retry"): it may have arrived.
 * - `cancelled`: there is no such message: none was made, it was taken out of the queue, or
 *   the backend handed it back.
 *
 * @exports ChatSend, noteChatSend, noteRequest, subscribeChatSends
 */
import type { ChatRequest } from '../types';

export type ChatSend =
  /** `tabId`: the chat tab it is sent from; the first message of one has no `sessionId`. */
  | { kind: 'sending'; clientId: string; sessionId?: string; tabId?: string; text: string; files?: string[] }
  | { kind: 'accepted'; clientId: string; waiting: boolean }
  | { kind: 'failed' | 'cancelled'; clientId: string };

const listeners = new Set<(e: ChatSend) => void>();

export function subscribeChatSends(l: (e: ChatSend) => void): () => void {
  listeners.add(l);
  return () => { listeners.delete(l); };
}

export function noteChatSend(e: ChatSend): void {
  for (const l of [...listeners]) {
    try { l(e); } catch (err) { console.error('[chatSends] listener failed', err); }
  }
}

/** The `sending` report of a request: its text, and the names of the files that go with it. */
export function noteRequest(request: ChatRequest, tabId?: string): void {
  if (!request.clientId) return;
  const text = request.message
    ?? (request.content ?? []).map((b) => (b.type === 'text' ? (b as { text: string }).text : '')).join('\n');
  const files = (request.content ?? []).map((b) => (b as { _filename?: string })._filename).filter((n) => n !== undefined);
  noteChatSend({ kind: 'sending', clientId: request.clientId, sessionId: request.sessionId, tabId, text, ...(files.length && { files }) });
}
