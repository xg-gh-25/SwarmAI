/**
 * Conversation — the messages of a chat, as the chat shows them and read-only (MessageBubble
 * `readOnly`): nothing in it can be answered, approved or sent. It opens at its end, where the
 * chat stopped; the messages before the last PREVIEW_TURNS turns come with a button.
 *
 * Its state is its own: never a tab's message store, which belongs to the tabs.
 *
 * @exports Conversation
 */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useTranslation } from 'react-i18next';
import type { ChatMessage } from '../../../types';
import type { ChatState } from '../../../stores/mainPlaceStore';
import { chatService } from '../../../services/chat';
import { MessageBubble } from '../../../pages/chat/components/MessageBubble';
import { PlanCardsContext, usePlanCardPlaces } from '../../../pages/chat/planCards';
import { mergeOlderMessages, toDisplayMessage } from '../../../pages/chat/utils';
import { Act } from '../../look';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { overlayQuery } from '../../layout/overlayQueries';

/** As many as a tab loads first (its INITIAL_TURNS), so they share the kept page. */
const PREVIEW_TURNS = 20;

/** `onReady`: its messages are there, or could not be read. */
export function Conversation({ id, state, onReady }: { id: string; state?: ChatState; onReady: (ready: boolean) => void }) {
  const { t } = useTranslation();
  const q = useQuery(overlayQuery.chatTurns(id, PREVIEW_TURNS));
  const [older, setOlder] = useState<{ messages: ChatMessage[]; hasMore: boolean } | null>(null);
  const [asking, setAsking] = useState<'no' | 'yes' | 'failed'>('no');
  // The last page is read again and moved on by a turn: what left it goes to the older ones,
  // or a turn would be missing between the two. Too far to join them: the older ones are
  // asked for again.
  const [page, setPage] = useState(q.data);
  if (q.data !== page) {
    setPage(q.data);
    if (older && page && q.data) {
      const at = page.messages.findIndex((m) => m.id === q.data.messages[0]?.id);
      if (at > 0) setOlder({ ...older, messages: [...older.messages, ...page.messages.slice(0, at)] });
      else if (at < 0) setOlder(null);
    }
  }
  const messages = useMemo(() => mergeOlderMessages((older?.messages ?? []).map(toDisplayMessage), (q.data?.messages ?? []).map(toDisplayMessage)), [older, q.data]);
  const planCards = usePlanCardPlaces(messages);
  const hasMore = older ? older.hasMore : !!q.data?.hasMore;
  const ready = !!q.data || q.isError;
  useEffect(() => { onReady(ready); }, [ready, onReady]);

  // a turn of it ended or began meanwhile
  const { refetch } = q;
  const was = useRef(state);
  useEffect(() => { if (was.current !== state) { was.current = state; void refetch(); } }, [state, refetch]);

  // at the end until the person moves: what is drawn late (a picture, a diagram) keeps it there
  const box = useRef<HTMLDivElement>(null);
  const inner = useRef<HTMLDivElement>(null);
  const atEnd = useRef(true);
  const keepFromEnd = useRef<number | null>(null);
  const settle = useCallback(() => {
    const el = box.current;
    if (!el) return;
    if (keepFromEnd.current !== null) { el.scrollTop = el.scrollHeight - keepFromEnd.current; keepFromEnd.current = null; } else if (atEnd.current) el.scrollTop = el.scrollHeight;
  }, []);
  useLayoutEffect(settle, [messages, settle]);
  useEffect(() => {
    if (!inner.current || typeof ResizeObserver === 'undefined') return undefined;
    const ro = new ResizeObserver(settle);
    ro.observe(inner.current);
    return () => ro.disconnect();
  }, [settle, ready]);
  const moved = () => { atEnd.current = false; };

  const oldest = useRef<string | undefined>(undefined);
  oldest.current = (messages.find((m) => m.role !== 'system') ?? messages[0])?.id;
  const askOlder = async () => {
    let first = oldest.current;
    if (!first || asking === 'yes') return;
    setAsking('yes');
    try {
      let before = await chatService.getSessionMessagesPage(id, PREVIEW_TURNS, first);
      // the page moved on meanwhile: this answer ends where nothing begins any more
      while (oldest.current && oldest.current !== first) {
        first = oldest.current;
        before = await chatService.getSessionMessagesPage(id, PREVIEW_TURNS, first);
      }
      atEnd.current = false;
      if (box.current) keepFromEnd.current = box.current.scrollHeight - box.current.scrollTop;
      setOlder((held) => ({ hasMore: before.hasMore, messages: [...before.messages, ...(held?.messages ?? [])] }));
      setAsking('no');
    } catch {
      setAsking('failed');
    }
  };

  return (
    <div ref={box} className="ch-messages" tabIndex={0} role="group" aria-label={t('ui.ChatsPage.messages')} onWheel={moved} onTouchMove={moved} onPointerDown={moved} onKeyDown={moved} data-testid="chat-messages">
      {q.isError && !q.data ? <OverlayError message={t('ui.ChatsPage.chatFailed')} onRetry={() => void q.refetch()} testid="chat-failed" />
        : !q.data ? <OverlayLoading testid="chat-loading" />
          : messages.length === 0 ? <p className="bt-calm">{t('ui.ChatsPage.noMessages')}</p>
            : (
              <div ref={inner} className="ch-column">
                {hasMore && (
                  <div className="ch-older">
                    <Act small icon="arrow_upward" disabled={asking === 'yes'} onClick={() => void askOlder()} data-testid="chat-older">
                      {t(asking === 'yes' ? 'ui.OverlayState.loading' : asking === 'failed' ? 'ui.ChatsPage.olderFailed' : 'ui.ChatsPage.older')}
                    </Act>
                  </div>
                )}
                <PlanCardsContext.Provider value={planCards}>
                  {messages.map((m) => <MessageBubble key={m.id} message={m} readOnly />)}
                </PlanCardsContext.Provider>
              </div>
            )}
    </div>
  );
}
