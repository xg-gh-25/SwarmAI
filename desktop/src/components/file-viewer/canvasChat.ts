/**
 * canvasChat — which chat the files of a Canvas belong to: where their comments are kept and
 * sent. A file beside a page, or on the Outputs page, has none.
 *
 * @exports CanvasChat, CanvasChatOf, useCommentSession, useCommentList
 */
import { createContext, useContext } from 'react';
import { tabList } from '../../services/canvasComments';
import { isRemote } from '../../services/remoteSession';

export interface CanvasChatOf {
  /** null: the tab has no session before its first message. */
  sessionId: string | null;
  tabId?: string;
}

export const CanvasChat = createContext<CanvasChatOf | null>(null);

/** The session a file shown here belongs to, on this machine: its versions are kept with it.
 *  Null when there is none: no chat, no session yet, or one that lives on a Hive. */
export function useCommentSession(): string | null {
  const sid = useContext(CanvasChat)?.sessionId ?? null;
  return sid && !isRemote(sid) ? sid : null;
}

/** The pending list a comment made here joins (services/canvasComments): the session's, or the
 *  tab's before its first message. Null: no chat, or a session that lives on a Hive (its files
 *  and its comments are not on this machine). */
export function useCommentList(): string | null {
  const chat = useContext(CanvasChat);
  if (!chat?.sessionId) return chat?.tabId ? tabList(chat.tabId) : null;
  return isRemote(chat.sessionId) ? null : chat.sessionId;
}
