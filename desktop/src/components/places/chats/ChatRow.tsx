/**
 * ChatRow — one chat of the list, a card: its name, whether it works or waits, when, where it
 * stopped (while a search is shown: the sentence that was found), and what it made. The whole
 * card opens it, as its chevron says; its files and its menu are buttons of their own above
 * that. Hover: its first message and its agent.
 *
 * @exports ChatRow
 */
import { memo, useId } from 'react';
import { useTranslation } from 'react-i18next';
import type { ChatSession } from '../../../types';
import type { ChatOutput, ChatSummary } from '../../../services/chat';
import type { FoundChat } from '../../../services/search';
import type { ChatState } from '../../../stores/mainPlaceStore';
import { Chevron } from '../../look';
import { State } from '../kit';
import { ChatMenu } from './ChatMenu';
import { Found, startNear } from './Found';
import { MadeFiles } from './MadeFiles';

/** How many files a row shows. */
export const ROW_FILES = 3;

export interface ChatRowProps {
  chat: ChatSession;
  name: string;
  when: string;
  /** said only when there is more than one to tell apart */
  agent?: string;
  state?: ChatState;
  summary?: ChatSummary;
  /** the words of the search shown, and what it found in this chat */
  words?: string;
  match?: FoundChat['match'];
  /** the words are in no sentence and not in its name: a step of its work holds them */
  inStep?: boolean;
  watch: (el: HTMLElement | null) => (() => void) | undefined;
  onRead: (c: ChatSession) => void;
  onDelete: (c: ChatSession) => void;
  onFile: (c: ChatSession, o: ChatOutput) => void;
}

export const ChatRow = memo(function ChatRow({ chat, name, when, agent, state, summary, words = '', match, inStep, watch, onRead, onDelete, onFile }: ChatRowProps) {
  const { t } = useTranslation();
  const id = useId();
  const line = match ? (
    <>{match.role === 'user' && <span className="ch-you">{t('ui.ChatsPage.youSaid')}</span>}<Found text={startNear(match.text, words)} words={words} /></>
  ) : summary?.conclusion ? <Found text={summary.conclusion} words={words} /> : null;
  return (
    <article ref={watch} className="lk-card ch-row" data-chat={chat.id} data-testid="chat-row"
      title={[agent, chat.title, match?.text].filter(Boolean).join('\n')}>
      <div className="ch-row-top">
        <button type="button" className="ch-open" data-opens="" onClick={() => onRead(chat)} aria-describedby={[state && `${id}-state`, `${id}-when`, line && `${id}-line`].filter(Boolean).join(' ')} data-testid="chat-name">
          <span className="lk-cut2"><Found text={name} words={words} /></span>
        </button>
        {state && <span id={`${id}-state`} className="ch-state"><State state={state}>{t(state === 'working' ? 'ui.ChatsPage.working' : 'ui.ChatsPage.waiting')}</State></span>}
        <time id={`${id}-when`} dateTime={chat.lastAccessedAt}>{when}</time>
        <Chevron />
        <ChatMenu name={name} onDelete={() => onDelete(chat)} />
      </div>
      {line && <p id={`${id}-line`} className="ch-line" data-found={match ? '' : undefined} data-testid="chat-line">{line}</p>}
      {/* its line's height, until it is known: the list does not move under the person */}
      {!line && !summary && <p className="ch-line" aria-hidden>{'\u00a0'}</p>}
      {inStep && <p className="ch-step" data-testid="chat-step">{t('ui.ChatsPage.inStep')}</p>}
      {summary && <MadeFiles summary={summary} stamp={chat.lastAccessedAt} show={ROW_FILES} onMore={() => onRead(chat)} onOpen={(o) => onFile(chat, o)} />}
    </article>
  );
});
