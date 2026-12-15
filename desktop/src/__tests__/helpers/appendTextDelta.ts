/**
 * Test helper: append a streamed text token to one message of a list, the way the
 * stream handler applies `applyTextDelta` to a single message through the
 * MessageStore. Tests that replay a turn over a plain message array use it.
 */
import { applyTextDelta } from '../../hooks/useChatStreamingLifecycle';
import type { Message } from '../../types';

export function appendTextDelta(messages: Message[], id: string, text: string, fresh = false): Message[] {
  return messages.map((m) => (m.id === id ? applyTextDelta(m, text, fresh) : m));
}
