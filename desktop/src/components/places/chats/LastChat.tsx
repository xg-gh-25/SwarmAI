/**
 * LastChat — the latest chat as the page's one large card: where it stopped, what it made,
 * and the two ways on: go on with it in a tab, or read it first. The days below leave it out.
 *
 * @exports LastChat
 */
import { memo, useId } from 'react';
import { useTranslation } from 'react-i18next';
import type { ChatSession } from '../../../types';
import { Act, Section } from '../../look';
import { State } from '../kit';
import { ChatMenu } from './ChatMenu';
import { ROW_FILES, type ChatRowProps } from './ChatRow';
import { MadeFiles } from './MadeFiles';

export const LastChat = memo(function LastChat({ chat, name, when, agent, state, summary, watch, onRead, onContinue, onDelete, onFile }:
  Omit<ChatRowProps, 'words' | 'match' | 'inStep'> & { onContinue: (c: ChatSession) => void }) {
  const { t } = useTranslation();
  const id = useId();
  const line = summary?.conclusion;
  const about = [`${id}-name`, state && `${id}-state`, `${id}-when`, line && `${id}-line`].filter(Boolean).join(' ');
  return (
    <section className="ch-last">
      <Section title={t('ui.ChatsPage.last')} icon="history" hue={5} />
      <article ref={watch} className="lk-focus" data-hue={0} data-chat={chat.id} data-testid="chat-row" title={[agent, chat.title].filter(Boolean).join('\n')}>
        <div className="ch-last-top">
          <div>
            <h3 id={`${id}-name`} className="lk-cut2" data-testid="chat-name">{name}</h3>
            <p className="ch-when">
              <time id={`${id}-when`} dateTime={chat.lastAccessedAt}>{when}</time>
              {state && <span id={`${id}-state`}><State state={state}>{t(state === 'working' ? 'ui.ChatsPage.working' : 'ui.ChatsPage.waiting')}</State></span>}
            </p>
          </div>
          <ChatMenu name={name} onDelete={() => onDelete(chat)} />
        </div>
        {line && <p id={`${id}-line`} className="ch-line" data-testid="chat-line">{line}</p>}
        {/* as in a row: its line's height until it is known */}
        {!summary && <p className="ch-line" aria-hidden>{'\u00a0'}</p>}
        {summary && <MadeFiles summary={summary} stamp={chat.lastAccessedAt} show={ROW_FILES} onMore={() => onRead(chat)} onOpen={(o) => onFile(chat, o)} />}
        <div className="lk-acts">
          <Act main icon="forum" onClick={() => onContinue(chat)} aria-describedby={about} data-testid="chat-last-continue">{t('ui.ChatsPage.continue')}</Act>
          <Act icon="article" onClick={() => onRead(chat)} aria-describedby={about} data-opens="" data-testid="chat-last-read">{t('ui.ChatsPage.read')}</Act>
        </div>
      </article>
    </section>
  );
});
