/**
 * ReadChat — one chat open for reading: the list it was opened from beside it, its name with
 * what it made, and its messages. "Continue" takes it to a tab.
 *
 * A file opened from it stands beside the conversation and the list goes; the arrow in the
 * head closes the file, which brings the list back. On a page too narrow for both, the list
 * is not shown and the same arrow leads to the whole list. ↑ and ↓ walk the list while no
 * file is open (with one open they walk its files: PageCanvas); in the messages themselves
 * they scroll.
 *
 * @exports ReadChat
 */
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type KeyboardEvent, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import type { ChatSession } from '../../../types';
import type { ChatOutput } from '../../../services/chat';
import { Ic, isTextField } from '../../bots/kit';
import { State } from '../kit';
import { usePageCanvas, usePageFileOrder, usePageSession } from '../PageCanvas';
import { usePageFile, type PageFile } from '../pageFiles';
import { whenText } from './chatDays';
import { ChatMenu } from './ChatMenu';
import { Conversation } from './Conversation';
import { MadeFiles } from './MadeFiles';
import type { ChatFacts } from './useChatFacts';

/** How many files the head shows before the others are asked for. */
const HEAD_FILES = 4;

export function ReadChat({ chat, chats, facts, agent, watch, titleRef, fileOf, onRead, onBack, onContinue, onDelete }: {
  chat: ChatSession;
  /** the list beside it */
  chats: ChatSession[];
  facts: ChatFacts;
  agent?: string;
  watch: (el: HTMLElement | null) => (() => void) | undefined;
  titleRef: RefObject<HTMLHeadingElement | null>;
  fileOf: (c: ChatSession, o: ChatOutput) => PageFile;
  onRead: (c: ChatSession) => void;
  onBack: () => void;
  onContinue: () => void;
  onDelete: (c: ChatSession) => void;
}) {
  const { t, i18n } = useTranslation();
  const canvas = usePageCanvas();
  const { file, side } = usePageFile('chats');
  const beside = !!file && side !== 'folded';
  const [ready, setReady] = useState(false);
  const { name, named } = facts.nameOf(chat);
  const summary = facts.summaryOf(chat);
  const state = facts.stateOf(chat);
  usePageSession(chat.id);
  usePageFileOrder(useMemo(() => (summary?.outputs ?? []).map((o) => fileOf(chat, o)), [summary, chat, fileOf]));

  const list = useRef<HTMLElement>(null);
  useLayoutEffect(() => { list.current?.querySelector('[aria-current]')?.scrollIntoView?.({ block: 'nearest' }); }, [chat.id, beside]);
  // the keyboard was in the list: it stays there, on the chat that is open now; what it was
  // on in the chat before is gone: on the name of this one
  useEffect(() => {
    if (list.current?.contains(document.activeElement)) list.current.querySelector<HTMLElement>('[aria-current]')?.focus({ preventScroll: true });
    else if (document.activeElement === document.body) titleRef.current?.focus({ preventScroll: true });
  }, [chat.id, titleRef]);
  // the arrow goes with the file: the keyboard stays with the chat
  const closeFile = () => { titleRef.current?.focus({ preventScroll: true }); canvas.close(); };
  const back = t(beside ? 'ui.ChatsPage.closeFile' : 'ui.ChatsPage.back');

  const onKeyDown = (e: KeyboardEvent) => {
    if (beside || (e.key !== 'ArrowDown' && e.key !== 'ArrowUp') || e.altKey || e.metaKey || e.ctrlKey || e.shiftKey || e.defaultPrevented
      || isTextField(e.target) || (e.target as Element).closest('[role="menu"], [aria-haspopup="menu"], .ch-messages')) return;
    const at = chats.findIndex((c) => c.id === chat.id);
    const to = at < 0 ? undefined : chats[at + (e.key === 'ArrowDown' ? 1 : -1)];
    e.preventDefault();
    if (to) onRead(to);
  };

  return (
    <div className="ch-read" data-file={beside || undefined} onKeyDown={onKeyDown} data-testid="chats-read">
      <nav ref={list} className="ch-side" data-scrolls aria-label={t('ui.ChatsPage.all')} data-testid="chats-side">
        <button type="button" className="ch-all" onClick={onBack} data-testid="chats-all"><Ic n="arrow_back" />{t('ui.ChatsPage.all')}</button>
        {chats.map((c) => (
          <button key={c.id} ref={watch} type="button" data-chat={c.id} className="ch-side-row text-left" title={c.title}
            aria-current={c.id === chat.id ? 'true' : undefined} onClick={() => onRead(c)} data-testid="chats-side-row">
            <b>{facts.nameOf(c).name}</b><small>{whenText(c.lastAccessedAt, i18n.language)}</small>
          </button>
        ))}
      </nav>
      <section className="ch-chat" aria-label={name}>
        <header className="ch-head">
          <button type="button" className="icon-btn-lg ch-back" onClick={beside ? closeFile : onBack} title={back} aria-label={back} data-testid="chats-back">
            <Ic n="arrow_back" />
          </button>
          <div className="ch-head-text">
            <h2 ref={titleRef} tabIndex={-1} title={named ? chat.title : undefined} data-testid="chat-title">{name}</h2>
            <p>
              <span>{[whenText(chat.lastAccessedAt, i18n.language), agent, t('ui.ChatsPage.readOnly')].filter(Boolean).join(' · ')}</span>
              {state && <State state={state}>{t(state === 'working' ? 'ui.ChatsPage.working' : 'ui.ChatsPage.waiting')}</State>}
            </p>
          </div>
          <button type="button" className="btn-md btn-primary" disabled={!ready} onClick={onContinue} data-testid="chat-continue">{t('ui.ChatsPage.continue')}</button>
          <ChatMenu name={name} onDelete={() => onDelete(chat)} />
          {summary && <MadeFiles key={chat.id} summary={summary} stamp={chat.lastAccessedAt} show={HEAD_FILES} unfold onOpen={(o) => canvas.open(fileOf(chat, o))} />}
        </header>
        <Conversation key={chat.id} id={chat.id} state={state} onReady={setReady} />
      </section>
    </div>
  );
}
