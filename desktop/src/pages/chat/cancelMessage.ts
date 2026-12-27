/**
 * cancelMessage — take back a message the session has not read yet: queued, or written
 * into the running turn (docs/design/chat-turn-liveness.md S3, 2026-10-24-chat-steer.md D9).
 *
 * The server decides. Cancelled: its bubble goes from every tab showing the session and
 * its text and attachments go back to the input box of the tab it was cancelled in.
 * Read or being sent: it stays, and a notice says it cannot be taken back.
 *
 * Key exports:
 * - ``cancelMessage`` — the whole flow, over the few things of ChatPage it needs.
 */
import type { TFunction } from 'i18next';
import type { UnifiedTab } from '../../hooks/useUnifiedTabState';
import type { MessageStore } from '../../stores/MessageStore';
import type { Message, UnifiedAttachment } from '../../types';
import { noteChatSend } from '../../services/chatSends';
import { tf } from './tf';

export interface CancelMessageDeps {
  tabs: ReadonlyMap<string, UnifiedTab>;
  store: (tabId: string) => MessageStore | undefined;
  cancelPending: (sessionId: string, clientId: string) => Promise<
    { result: 'cancelled'; text?: string; blocks?: number } | { result: 'claimed' | 'missing' }>;
  /** puts the message in front of the tab's draft */
  giveBack: (tabId: string, message: { text: string; attachments: UnifiedAttachment[] }) => void;
  notice: (tab: UnifiedTab, sessionId: string, n: { id: string; severity: 'info' | 'warning'; message: string }) => void;
  sync: (tabId: string) => void;
  t: TFunction;
}

export async function cancelMessage(d: CancelMessageDeps, tabId: string, messageId: string): Promise<void> {
  const tab = d.tabs.get(tabId);
  const bubble = d.store(tabId)?.messages.find((m) => m.id === messageId);
  const sid = tab?.sessionId;
  if (!tab || !sid || !bubble) return;
  const cid = (bubble.metadata?.client_id as string | undefined) ?? messageId;
  const steer = !!bubble.steerWaiting;   // as the user saw it when they clicked
  const say = (severity: 'info' | 'warning', message: string) =>
    d.notice(tab, sid, { id: `cancel-queued-${cid}`, severity, message });
  let answer: Awaited<ReturnType<CancelMessageDeps['cancelPending']>>;
  try {
    answer = await d.cancelPending(sid, cid);
  } catch {
    say('warning', tf(d.t, 'chat.queued.cancelFailed', 'Could not cancel the message. Try again.'));
    return;
  }
  if (answer.result !== 'cancelled') {
    if (steer) say('info', tf(d.t, 'chat.steer.alreadyRead', 'That message was already read, so it cannot be taken back.'));
    else if (answer.result === 'claimed') say('info', tf(d.t, 'chat.queued.alreadySending', 'That message is already being sent.'));
    if (answer.result === 'missing' && !steer) {
      tab._queuedLocal?.delete(cid);
      tab._unsentRequests?.delete(cid);
      if (tab._serverQueue) tab._serverQueue = tab._serverQueue.filter((p) => p.clientId !== cid);
      d.sync(tabId);
    }
    return;
  }
  noteChatSend({ kind: 'cancelled', clientId: cid });
  // every tab showing this session (a restored layout may hold two)
  let sent: { text: string; attachments: UnifiedAttachment[] } | undefined;
  const isIt = (m: Message) => m.id === messageId || (m.metadata?.client_id as string | undefined) === cid;
  for (const [id, other] of d.tabs.entries()) {
    if (other.sessionId !== sid) continue;
    sent ??= other._sentDrafts?.get(cid);
    other._sentDrafts?.delete(cid);
    other._queuedLocal?.delete(cid);
    other._steerLocal?.delete(cid);
    other._unsentRequests?.delete(cid);
    if (other._serverQueue) other._serverQueue = other._serverQueue.filter((p) => p.clientId !== cid);
    if (other._serverSteering) other._serverSteering = other._serverSteering.filter((s) => s.clientId !== cid);
    (other._cancelledCids ??= new Set()).add(cid);
    d.store(id)?.remove(isIt);
    d.sync(id);
  }
  if (d.tabs.get(tabId)?.sessionId !== sid) return;   // the tab went to another session meanwhile
  // what was sent from a tab still open; else the server's text (the bubble of a tab that
  // did not send it holds a short preview), and the files have to be attached again
  const shown = bubble.content.find((b) => b.type === 'text') as { text: string } | undefined;
  const text = sent?.text ?? answer.text ?? shown?.text ?? '';
  d.giveBack(tabId, { text: text === '[Attachments]' ? '' : text, attachments: sent?.attachments ?? [] });
  if (!sent && (answer.blocks ?? 1) > 1) {
    say('info', tf(d.t, 'chat.steer.attachAgain', 'The message is back in the input box. Attach its files again.'));
  }
}
