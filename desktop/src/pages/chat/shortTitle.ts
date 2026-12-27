/**
 * shortTitle — the few words a chat's tab shows (backend core/session_titles).
 *
 * A tab's own title is the first words of the first message. Once the session exists the
 * backend is asked for a short title, which it makes once and keeps, so a later start of
 * the app gets it at once. Until it is there, or when there is none, the tab keeps the
 * first words; the tab's hover always shows those.
 *
 * A list of chats (All Chats, Usage) names its rows the same way: `useShortTitles(ids)` asks
 * for the ones it shows, ASK_MANY at a time, each at most once per start of the app.
 *
 * @exports useShortTitle, useShortTitles
 */
import { useEffect, useRef, useSyncExternalStore } from 'react';
import { useQuery } from '@tanstack/react-query';
import { chatService } from '../../services/chat';

/** Asked again a few times while there is none: the first message may not be stored yet. */
const RETRY_MS = 15_000;
const TRIES = 3;

/** `working`: a turn of the chat runs. When it ends and there is still no title (the first
 *  message was stored late, the model could not be reached then), it is asked for again. */
export function useShortTitle(sessionId: string | undefined, working = false): string | null {
  const { data, refetch } = useQuery({
    queryKey: ['short-title', sessionId],
    queryFn: () => chatService.shortTitle(sessionId as string),
    enabled: !!sessionId,
    staleTime: Infinity,
    gcTime: Infinity,
    retry: false,
    refetchInterval: (q) => (!q.state.data && q.state.dataUpdateCount + q.state.errorUpdateCount < TRIES ? RETRY_MS : false),
  });
  const worked = useRef(working);
  useEffect(() => {
    const ended = worked.current && !working;
    worked.current = working;
    if (ended && sessionId && !data) void refetch();
  }, [working, sessionId, data, refetch]);
  return data ?? null;
}

const ASK_MANY = 40;
const ASK_AFTER_MS = 300;
// what this start of the app asked for, and got: shared by every list
let named: Readonly<Record<string, string>> = {};
const asked = new Set<string>();
const waiting = new Set<string>();
const listeners = new Set<() => void>();
let timer: ReturnType<typeof setTimeout> | null = null;
let asking = false;

async function askNext(): Promise<void> {
  timer = null;
  if (asking) return;
  asking = true;
  try {
    while (waiting.size) {
      const ids = [...waiting].slice(0, ASK_MANY);
      ids.forEach((id) => { waiting.delete(id); });
      try {
        const got = await chatService.shortTitles(ids);
        named = { ...named, ...got };
        listeners.forEach((l) => l());
      } catch { /* the rows keep the first words; asked again at the next start */ }
    }
  } finally {
    asking = false;
  }
}

/** The short titles made for `ids` so far, by session id. Pass only the chats on screen that
 *  have none yet: each new one costs a share of a model call. */
export function useShortTitles(ids: string[]): Readonly<Record<string, string>> {
  const key = ids.join(' ');
  useEffect(() => {
    for (const id of key ? key.split(' ') : []) {
      if (asked.has(id)) continue;
      asked.add(id);
      waiting.add(id);
    }
    if (waiting.size && !timer) timer = setTimeout(() => void askNext(), ASK_AFTER_MS);
  }, [key]);
  return useSyncExternalStore((l) => { listeners.add(l); return () => { listeners.delete(l); }; }, () => named);
}

/** tests */
export function _resetShortTitles(): void {
  named = {}; asked.clear(); waiting.clear();
  if (timer) clearTimeout(timer);
  timer = null;
}
