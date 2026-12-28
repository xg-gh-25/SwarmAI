/**
 * injectChatInput — the ONE typed contract for the `swarm:inject-chat-input`
 * window event that lands a prompt string into the active chat tab's input box.
 *
 * Before this module the event was an untyped `CustomEvent` whose
 * `{ text, focus?, autoSend? }` detail shape was re-declared inline at every
 * dispatcher (ChatPage's two dispatch handlers + FileEditorCore's review-feedback
 * path) and at the listener (ChatInput). A field rename or a new field would drift
 * silently across those 4 sites — the ACT/SENSE-contract bug class the OverlayHost
 * re-architecture named. This module makes the event name + payload a single
 * exported contract that all 4 sites import.
 *
 * The const value MUST stay byte-identical (`swarm:inject-chat-input`) — external
 * listeners key on the literal string.
 *
 * @exports INJECT_CHAT_INPUT, InjectChatInputDetail, InjectOutcome, dispatchInjectChatInput, injectDispatchedPrompt
 */

import type { UnifiedAttachment } from '../../types';

/** The window event name. Byte-identical to the historical literal — do not rename. */
export const INJECT_CHAT_INPUT = 'swarm:inject-chat-input';

/** The event payload. `text` is required; `focus`/`autoSend` default to falsy. */
export interface InjectChatInputDetail {
  /** The prompt/text to drop into the active tab's input box. */
  text: string;
  /** Move keyboard focus to the textarea after injecting (default false). */
  focus?: boolean;
  /** Immediately send the message instead of waiting for the user (default false).
   *  Overlay dispatch keeps this false (user reviews + sends); the file-review
   *  feedback path sets it true. */
  autoSend?: boolean;
  /** Add `text` after what the user already typed (a blank line between) instead of
   *  replacing it. The Canvas "attach selection to chat" uses it (default false).
   *  With `autoSend`: sent only when the box was empty; when the user had typed
   *  something, the text is appended and focused, not sent, so their draft is
   *  neither wiped nor sent with it (the Canvas review comments use this). */
  append?: boolean;
  /** With `append`: texts earlier injects may have left in the draft. The first one the draft
   *  still holds is replaced by `text` and the others leave it, so the same comments are not
   *  in it twice. */
  replaces?: string[];
  /** With `autoSend`: the id the sent message gets (services/clientId), for a sender that
   *  follows what becomes of it (services/chatSends). */
  clientId?: string;
  /** Images that belong to `text` (the crops of comments on a picture): attached to the message
   *  it is sent with, or to the draft it is added to. They take the place of those an earlier
   *  text brought (UnifiedAttachment.commentId), as `replaces` does for its words; [] only
   *  takes them out. A text with this field is added to files the person attached, not sent
   *  with them. */
  attachments?: UnifiedAttachment[];
  /** The chat tab it is for, when it was not dispatched in the click itself: nothing happens
   *  once another tab is the active one, or the tab shows another session than `sessionId`
   *  (null: any session) (outcome 'elsewhere'). */
  tabId?: string;
  sessionId?: string | null;
  /** Written back by the listener (ChatInput) while the event is dispatched: what it did
   *  with the text. Absent when no chat input is listening (e.g. a read-only tab). */
  outcome?: InjectOutcome;
}

/** What became of an injected text: sent to the agent, added after the user's draft
 *  (not sent), filled into the box (not sent), nothing listened, or it was for another chat
 *  than the one shown now (`tabId`). */
export type InjectOutcome = 'sent' | 'appended' | 'filled' | 'none' | 'elsewhere';

/** Dispatch the typed inject event. The single sanctioned way to fire it — callers
 *  never hand-build the CustomEvent, so the name + shape can't drift. */
export function dispatchInjectChatInput(detail: InjectChatInputDetail): InjectOutcome {
  const d: InjectChatInputDetail = { ...detail, outcome: undefined };
  // dispatchEvent runs the listeners synchronously, so their outcome is known on return.
  window.dispatchEvent(new CustomEvent<InjectChatInputDetail>(INJECT_CHAT_INPUT, { detail: d }));
  return d.outcome ?? 'none';
}

/** Land a dispatched prompt (an overlay's "hand this to chat") in the active tab's
 *  input, focused. Filled and left for the user unless `opts.autoSend` is true —
 *  a person's explicit "send now" click (Need You ↑). */
export function injectDispatchedPrompt(prompt: string, opts?: { autoSend?: boolean }): void {
  dispatchInjectChatInput({ text: prompt, focus: true, autoSend: opts?.autoSend === true });
}
