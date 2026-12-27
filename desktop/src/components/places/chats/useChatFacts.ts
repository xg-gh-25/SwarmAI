/**
 * useChatFacts — what a list says of a chat beside its row: its short title, where it stopped
 * and what it made, and whether it works or waits for an answer.
 *
 * - The title: the one kept, else made for the chats on screen (pages/chat/shortTitle), else
 *   the first words of its first message.
 * - The summary: asked for the chats on screen only (overlayQueries `chatSummary`), again once
 *   a chat changed. The one held stays until the newer one is there.
 * - The state is the one its tab shows (stores/mainPlaceStore `useChatStates`): only a chat in
 *   a tab has one.
 *
 * @exports ChatFacts, useChatFacts
 */
import { useCallback, useEffect, useRef } from 'react';
import { useQueries, useQueryClient, type UseQueryResult } from '@tanstack/react-query';
import type { ChatSession } from '../../../types';
import type { ChatSummary } from '../../../services/chat';
import { useShortTitles } from '../../../pages/chat/shortTitle';
import { useChatStates, type ChatState } from '../../../stores/mainPlaceStore';
import { overlayQuery } from '../../layout/overlayQueries';

/** A chat used in the last hours may still be written to without its time moving. */
const SETTLED_AFTER_MS = 6 * 60 * 60_000;

export interface ChatFacts {
  /** `named`: not its first words, which then say something more */
  nameOf: (c: ChatSession) => { name: string; named: boolean };
  summaryOf: (c: ChatSession) => ChatSummary | undefined;
  stateOf: (c: ChatSession) => ChatState | undefined;
}

/** `rows`: the chats on screen whose summary is shown; `names`: those that show only a name. */
export function useChatFacts(rows: ChatSession[], names: ChatSession[]): ChatFacts {
  const states = useChatStates();
  // what started by itself has a title that says what it is about
  const made = useShortTitles([...new Set([...rows, ...names].filter((c) => !c.shortTitle && !c.unattended).map((c) => c.id))]);
  // a turn began or ended: what was read of that chat before says nothing of it
  const qc = useQueryClient();
  const before = useRef(states);
  useEffect(() => {
    const was = before.current;
    before.current = states;
    for (const id of new Set([...Object.keys(was), ...Object.keys(states)])) {
      if (was[id] !== states[id]) void qc.invalidateQueries({ queryKey: ['chat-summary', id] });
    }
  }, [states, qc]);
  const now = Date.now();
  const fresh = useQueries({
    queries: rows.map((c) => ({
      ...overlayQuery.chatSummary(c.id, `${c.lastAccessedAt} ${states[c.id] ?? ''}`, !states[c.id] && now - Date.parse(c.lastAccessedAt) > SETTLED_AFTER_MS),
      select: (s: ChatSummary | null) => ({ id: c.id, s }),
    })),
    combine: useCallback((all: UseQueryResult<{ id: string; s: ChatSummary | null }>[]) =>
      Object.fromEntries(all.flatMap(({ data }) => (data?.s ? [[data.id, data.s] as const] : []))), []),
  });
  const held = useRef<Record<string, ChatSummary>>({});
  held.current = { ...held.current, ...fresh };
  return {
    nameOf: (c) => { const short = c.shortTitle ?? made[c.id]; return { name: short ?? c.title, named: !!short }; },
    summaryOf: (c) => held.current[c.id],
    stateOf: (c) => states[c.id],
  };
}
