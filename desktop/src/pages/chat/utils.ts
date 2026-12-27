import type { Message, ContentBlock } from '../../types';
// (ToolUseContent fields accessed via narrowed ContentBlock — no extra import needed)
import type { PendingQuestion } from './types';

/**
 * Convert a DB-loaded message row into a display `Message`.
 *
 * Shared by ChatPage (session load / pagination / restore) and a chat opened for reading in
 * All Chats (components/places/chats), so both use one mapping.
 *
 * Marks DB-loaded text/thinking blocks as `_confirmed`: they are authoritative
 * history, and without the flag a subsequent streaming assistant event would
 * treat them as provisional and WIPE them (structural reconciliation replaces
 * unconfirmed blocks).
 */
export function toDisplayMessage(
  msg: { id: string; role: string; content: ContentBlock[]; createdAt: string; model?: string;
         metadata?: { client_id?: string; [key: string]: unknown }; rowRevs?: Record<string, number> },
): Message {
  return {
    id: msg.id,
    role: msg.role as 'user' | 'assistant' | 'system',
    content: (msg.content as ContentBlock[]).map((block) =>
      (block.type === 'text' || block.type === 'thinking')
        ? { ...block, _confirmed: true }
        : block,
    ),
    timestamp: msg.createdAt,
    model: msg.model,
    // Preserve the backend correlation key. toMessageCamelCase already carries
    // metadata.client_id on every DB fetch; this converter is the ONE seam that
    // used to DROP it — so an initial-load / load-older bubble arrived KEYLESS and
    // a later mid-turn-cut reconcile (whose merged DB id differs from this bubble's
    // id — the backend uses the first-in-tail row id) could not correlate → a
    // DUPLICATE half-bubble. Carrying client_id here closes that entrance at the
    // single chokepoint every DB-load path funnels through (run_03d6ee38). The
    // display id stays the canonical DB id (pagination `before_id` cursor unaffected).
    ...(msg.metadata ? { metadata: msg.metadata } : {}),
    ...(msg.rowRevs ? { rowRevs: msg.rowRevs } : {}),
  };
}

/**
 * Concatenate a page of older messages in front of the current messages,
 * merging the page boundary when both sides are assistant messages.
 *
 * The backend persists each agentic turn as a separate DB row and merges
 * consecutive assistant rows per-fetch (see `_merge_consecutive_assistant_messages`).
 * But a single agent response whose rows straddle a pagination boundary is
 * split across two fetches — the backend cannot merge across fetches. Without
 * this seam merge, "load older" would render the response as two bubbles.
 *
 * Rule: if the LAST message of `older` and the FIRST message of `current` are
 * both assistant, their content blocks are concatenated into one message that
 * keeps the older message's id/timestamp (stable anchor for the cursor) and
 * the newer message's model (most recent attribution).
 *
 * Pure function — does not mutate either input array or their messages.
 */
export function mergeOlderMessages(
  older: Message[],
  current: Message[],
): Message[] {
  if (older.length === 0) return current;
  if (current.length === 0) return older;

  const lastOlder = older[older.length - 1];
  const firstCurrent = current[0];

  if (lastOlder.role === 'assistant' && firstCurrent.role === 'assistant') {
    const mergedBoundary: Message = {
      ...lastOlder,
      content: [
        ...(lastOlder.content as ContentBlock[]),
        ...(firstCurrent.content as ContentBlock[]),
      ],
      // Newer message's model wins (most recent attribution).
      model: firstCurrent.model ?? lastOlder.model,
      // the merged bubble holds both sides' rows
      ...(lastOlder.rowRevs || firstCurrent.rowRevs
        ? { rowRevs: { ...lastOlder.rowRevs, ...firstCurrent.rowRevs } } : {}),
    };
    return [
      ...older.slice(0, -1),
      mergedBoundary,
      ...current.slice(1),
    ];
  }

  return [...older, ...current];
}

/**
 * Resolve the toolUseId of the question the active tab should render as
 * answerable (Root 3 / 3A — AskUserQuestion surfacing fix).
 *
 * Background: `ContentBlockRenderer` enables the AskUserQuestion submit only
 * when `pendingToolUseId === block.toolUseId`. That prop was sourced ONLY from
 * React `pendingQuestion` state, which is null on background tabs and during the
 * mid-stream stale-ref window (`setPendingQuestion` is gated by `isActiveTab` in
 * useChatStreamingLifecycle). The per-tab cache (`tabState.pendingQuestion`) is
 * populated regardless, so we fall back to it — the question stays answerable.
 *
 * PIT71/PIT74 cross-tab-leak guard: the caller MUST pass ONLY the ACTIVE tab's
 * cache as `activeTabPending`. ChatPage renders only the active tab's messages,
 * so a question from a different tab is never an input here and can never leak.
 *
 * Pure function. Returns `undefined` (never `''`) when there is no live question.
 */
export function resolvePendingToolUseId(
  reactPending: PendingQuestion | null | undefined,
  activeTabPending: PendingQuestion | null | undefined,
): string | undefined {
  const id = reactPending?.toolUseId || activeTabPending?.toolUseId;
  return id ? id : undefined;
}
