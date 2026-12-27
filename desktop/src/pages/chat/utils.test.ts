/**
 * chat/utils: the pagination seam (one reply that straddles two pages is one bubble) and the
 * question a prompt block answers.
 */

import { describe, it, expect } from 'vitest';
import { mergeOlderMessages, resolvePendingToolUseId } from './utils';
import type { PendingQuestion } from './types';
import type { Message, ContentBlock } from '../../types';

// ============== mergeOlderMessages (pagination seam) ==============

describe('mergeOlderMessages', () => {
  const asst = (id: string, text: string, model?: string): Message => ({
    id,
    role: 'assistant',
    content: [{ type: 'text', text } as ContentBlock],
    timestamp: id,
    model,
  });
  const user = (id: string, text: string): Message => ({
    id,
    role: 'user',
    content: [{ type: 'text', text } as ContentBlock],
    timestamp: id,
  });

  it('returns current when older is empty', () => {
    const cur = [asst('a1', 'hi')];
    expect(mergeOlderMessages([], cur)).toBe(cur);
  });

  it('returns older when current is empty', () => {
    const old = [asst('a1', 'hi')];
    expect(mergeOlderMessages(old, [])).toBe(old);
  });

  it('merges boundary when both sides are assistant', () => {
    // older page ends with assistant turn 1; current page starts with turn 2
    const older = [user('u1', 'q'), asst('a1', 'part one', 'sonnet')];
    const current = [asst('a2', ' part two', 'opus'), user('u2', 'q2')];
    const result = mergeOlderMessages(older, current);

    // u1, merged-assistant, u2 → 3 messages (a1+a2 collapsed)
    expect(result).toHaveLength(3);
    expect(result[0].id).toBe('u1');
    expect(result[1].id).toBe('a1'); // older anchor id retained
    expect(result[1].content.map((b) => (b as { text: string }).text)).toEqual([
      'part one',
      ' part two',
    ]);
    expect(result[1].model).toBe('opus'); // newer model wins
    expect(result[2].id).toBe('u2');
  });

  it('does NOT merge when boundary is user → assistant', () => {
    const older = [asst('a1', 'resp'), user('u1', 'next q')];
    const current = [asst('a2', 'resp2')];
    const result = mergeOlderMessages(older, current);
    expect(result).toHaveLength(3);
    expect(result.map((m) => m.id)).toEqual(['a1', 'u1', 'a2']);
  });

  it('does NOT merge when boundary is assistant → user', () => {
    const older = [asst('a1', 'resp')];
    const current = [user('u1', 'q'), asst('a2', 'resp2')];
    const result = mergeOlderMessages(older, current);
    expect(result).toHaveLength(3);
    expect(result.map((m) => m.id)).toEqual(['a1', 'u1', 'a2']);
  });

  it('does not mutate the input arrays or messages', () => {
    const olderMsg = asst('a1', 'one');
    const olderContent = olderMsg.content;
    const older = [olderMsg];
    const current = [asst('a2', 'two')];
    mergeOlderMessages(older, current);
    // Original content array length unchanged (no in-place concat)
    expect(olderMsg.content).toBe(olderContent);
    expect(olderMsg.content).toHaveLength(1);
    expect(older).toHaveLength(1);
  });
});

// ============== resolvePendingToolUseId (Root 3 / 3A — AskUserQuestion surfacing) ==============
//
// The bug: ChatPage sourced pendingToolUseId ONLY from React `pendingQuestion`
// state, which is null on background tabs / mid-switch (setPendingQuestion gated
// by isActiveTab in useChatStreamingLifecycle.ts:2001). The per-tab cache
// (tabState.pendingQuestion) IS populated regardless. resolvePendingToolUseId
// derives the renderer prop from the cache fallback so the question is answerable.
//
// PIT71 guard: it must source ONLY from the ACTIVE tab's cache — never another
// tab's — because ChatPage renders only the active tab's messages.
describe('resolvePendingToolUseId (Root 3 / 3A)', () => {
  const q = (id: string): PendingQuestion => ({ toolUseId: id, questions: [] });

  it('AC2: React state null but active-tab cache populated → returns cache toolUseId (form stays enabled)', () => {
    expect(resolvePendingToolUseId(null, q('tu-cache-1'))).toBe('tu-cache-1');
  });

  it('prefers React state when present (live same-tab case)', () => {
    expect(resolvePendingToolUseId(q('tu-react'), q('tu-cache'))).toBe('tu-react');
  });

  it('returns undefined when neither React state nor cache has a question', () => {
    expect(resolvePendingToolUseId(null, null)).toBeUndefined();
  });

  it('AC5 (PIT71 guard): only the ACTIVE tab cache is passed in — a non-active tab question is never the source', () => {
    // Caller passes ONLY the active tab's cache. Simulate active tab having no
    // question while a (different) background tab does: the background question
    // is simply not an argument, so it can never leak.
    const activeTabCache = null; // active tab has no pending question
    expect(resolvePendingToolUseId(null, activeTabCache)).toBeUndefined();
  });

  it('cache with empty toolUseId is treated as no question (undefined, not "")', () => {
    expect(resolvePendingToolUseId(null, { toolUseId: '', questions: [] })).toBeUndefined();
  });
});
