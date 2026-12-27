/**
 * shortTitle — the few words a chat's tab shows (backend core/session_titles).
 *
 * A tab's own title is the first words of the first message. Once the session exists the
 * backend is asked for a short title, which it makes once and keeps, so a later start of
 * the app gets it at once. Until it is there, or when there is none, the tab keeps the
 * first words; History and the tab's hover always show those.
 *
 * @exports useShortTitle
 */
import { useEffect, useRef } from 'react';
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
