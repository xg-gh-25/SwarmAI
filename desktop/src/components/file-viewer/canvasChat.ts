/**
 * canvasChat — which chat the files of a Canvas belong to: where their comments are kept and
 * sent. A file beside a page, or on the Outputs page, has none.
 *
 * @exports CanvasChat, CanvasChatOf, useCommentSession
 */
import { createContext, useContext } from 'react';
import { isRemote } from '../../services/remoteSession';

export interface CanvasChatOf {
  /** null: the tab has no session before its first message. */
  sessionId: string | null;
  tabId?: string;
}

export const CanvasChat = createContext<CanvasChatOf | null>(null);

/** The session whose pending list a comment made here joins (services/canvasComments); null
 *  when there is none: no chat, no session yet, or a session that lives on a Hive (its files
 *  and its comments are not on this machine). */
export function useCommentSession(): string | null {
  const sid = useContext(CanvasChat)?.sessionId ?? null;
  return sid && !isRemote(sid) ? sid : null;
}
