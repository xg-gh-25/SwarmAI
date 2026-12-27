/**
 * useReviewMode — the comments of the editor's file, and its Review mode (the gutter whose
 * lines take a comment).
 *
 * Comments are a batch: every entry point (a gutter line, a diff line, a text selection in
 * the source view or the markdown preview) adds to the same list, sent as ONE message.
 *
 * Where the list is kept:
 * - with a chat session: in the session's one list of all files (services/canvasComments,
 *   kept by the backend). This hook shows the part of it that is about this file;
 * - before a tab's first message there is no session: in this hook, and in sessionStorage by
 *   tab and file so it survives a switch of file or tab. When the tab gets its session, what
 *   was not sent moves to the session's list.
 *
 * Key exports:
 * - `useReviewMode(content, filePath?, chat?)` — Hook returning review state + actions
 * - `ReviewComment`                     — Comment data interface (utils/reviewMessage)
 */

import { useState, useCallback, useMemo, useEffect } from 'react';
import { findNearestHeading } from '../utils/sectionDetect';
import { formatReview, hasLines, type DiffContext, type ReviewComment } from '../utils/reviewMessage';
import {
  addCanvasComment, clearCanvasComments, removeCanvasComment, sameFile, toAnchor, toReview, updateCanvasComment, useCanvasComments,
} from '../services/canvasComments';

export { hasLines };
export type { DiffContext, ReviewComment };

// ── sessionStorage persistence (survives tab switch, cleared on window close) ──
const STORAGE_PREFIX = 'swarm:review-comments:';

function loadComments(place: string | undefined): ReviewComment[] {
  if (!place) return [];
  try {
    const raw = sessionStorage.getItem(STORAGE_PREFIX + place);
    return raw ? JSON.parse(raw) : [];
  } catch {
    return [];
  }
}

function saveComments(place: string | undefined, comments: ReviewComment[]): void {
  if (!place) return;
  try {
    if (comments.length === 0) {
      sessionStorage.removeItem(STORAGE_PREFIX + place);
    } else {
      sessionStorage.setItem(STORAGE_PREFIX + place, JSON.stringify(comments));
    }
  } catch {
    // sessionStorage full or unavailable — degrade silently
  }
}

function generateId(): string {
  return `rc-${crypto.randomUUID()}`;
}

const NO_COMMENTS: ReviewComment[] = [];

/** The tab `tabId` got its session: what was written on any of its files before its first
 *  message, and not sent, moves to the session's list. */
export function moveTabComments(session: string, tabId: string): void {
  const prefix = `${STORAGE_PREFIX}${tabId}:`;
  for (const key of Object.keys(sessionStorage).filter((k) => k.startsWith(prefix))) {
    const waiting = loadComments(key.slice(STORAGE_PREFIX.length));
    sessionStorage.removeItem(key);
    waiting.forEach((c) => addCanvasComment(session, key.slice(prefix.length), c.text, toAnchor(c)));
  }
}

/** The chat this file is shown in: its session's list keeps the comments (null: none yet). */
export interface ReviewChat { session: string | null; tabId?: string }

export function useReviewMode(content: string, filePath?: string, chat?: ReviewChat) {
  const session = chat?.session ?? null;
  const place = filePath && chat?.tabId ? `${chat.tabId}:${filePath}` : filePath;
  const [isReviewMode, setIsReviewMode] = useState(false);
  // With the place they belong to: a render after a switch still holds the previous one's.
  const [held, setHeld] = useState<{ place?: string; list: ReviewComment[] }>(() => ({ place, list: loadComments(place) }));
  const local = held.place === place ? held.list : NO_COMMENTS;
  const setLocal = useCallback((change: (prev: ReviewComment[]) => ReviewComment[]) => {
    setHeld((h) => ({ place, list: change(h.place === place ? h.list : loadComments(place)) }));
  }, [place]);
  const [activePopoverLine, setActivePopoverLine] = useState<number | null>(null);
  const [editingCommentId, setEditingCommentId] = useState<string | null>(null);

  // Another file (or tab): the comments made on it earlier. The previous ones are stored.
  useEffect(() => {
    if (held.place === place) return;
    const restored = loadComments(place);
    setHeld({ place, list: restored });
    if (restored.length > 0) setIsReviewMode(true);  // Re-enter review mode if comments exist
  }, [place, held.place]);

  // Sync to sessionStorage on every comment mutation
  useEffect(() => { saveComments(held.place, held.list); }, [held]);

  // The tab got its session: what was written before its first message, and not sent, moves
  // to the session's list. Read from the store of this very tab and file.
  useEffect(() => {
    if (!session || !filePath) return;
    const waiting = loadComments(place);
    if (waiting.length === 0) return;
    saveComments(place, []);
    setHeld({ place, list: [] });
    waiting.forEach((c) => addCanvasComment(session, filePath, c.text, toAnchor(c)));
  }, [session, place, filePath]);
  useEffect(() => { if (session && chat?.tabId) moveTabComments(session, chat.tabId); }, [session, chat?.tabId]);

  const listed = useCanvasComments(session).pending;
  const comments = useMemo(
    () => (session && filePath ? listed.filter((c) => sameFile(c.path, filePath)).map(toReview) : local),
    [session, filePath, listed, local],
  );
  /** Into the list; the comment as the list has it (its id is the list's). */
  const add = useCallback((c: ReviewComment): ReviewComment => {
    if (session && filePath) return toReview(addCanvasComment(session, filePath, c.text, toAnchor(c)));
    setLocal((prev) => [...prev, c]);
    return c;
  }, [session, filePath, setLocal]);

  const contentLines = useMemo(() => content.split('\n'), [content]);

  const addComment = useCallback(
    (lineStart: number, lineEnd: number, text: string, diffContext?: DiffContext) => {
      const heading = findNearestHeading(contentLines, lineStart);
      // Capture the original line content for "applied" detection
      const originalLineContent = contentLines[lineStart - 1] ?? '';
      const comment: ReviewComment = {
        id: generateId(),
        lineStart,
        lineEnd,
        text,
        sectionHeading: heading,
        timestamp: Date.now(),
        diffContext,
        originalLineContent,
      };
      const added = add(comment);
      setActivePopoverLine(null);
      setEditingCommentId(null);
      return added;
    },
    [contentLines, add],
  );

  /** Add a comment on a selection. `lines` is the selection's source lines, or null
   *  when the preview it was made in cannot tell them. */
  const addSelectionComment = useCallback(
    (quote: string, text: string, lines: [number, number] | null): ReviewComment => {
      const [lineStart, lineEnd] = lines ?? [0, 0];
      const comment: ReviewComment = {
        id: generateId(),
        lineStart,
        lineEnd,
        text,
        sectionHeading: lines ? findNearestHeading(contentLines, lineStart) : null,
        timestamp: Date.now(),
        originalLineContent: lines ? contentLines[lineStart - 1] ?? '' : undefined,
        quote,
      };
      return add(comment);
    },
    [contentLines, add],
  );

  /** The id of the comment that has the new words; null when none does (it went out as it is). */
  const updateComment = useCallback(
    (id: string, text: string): string | null => {
      setEditingCommentId(null);
      setActivePopoverLine(null);
      if (session) return updateCanvasComment(session, id, text);
      setLocal((prev) => prev.map((c) => (c.id === id ? { ...c, text } : c)));
      return id;
    },
    [session, setLocal],
  );

  const removeComment = useCallback((id: string) => {
    if (session) removeCanvasComment(session, id);
    else setLocal((prev) => prev.filter((c) => c.id !== id));
    setEditingCommentId(null);
    setActivePopoverLine(null);
  }, [session, setLocal]);

  const clearComments = useCallback(() => {
    if (session) clearCanvasComments(session);
    else setLocal(() => []);
    setActivePopoverLine(null);
    setEditingCommentId(null);
    // useEffect sync handles sessionStorage cleanup via comments=[]
  }, [session, setLocal]);

  /** Get the comment for a specific line (if any). */
  const getCommentForLine = useCallback(
    (lineNumber: number): ReviewComment | undefined =>
      comments.find(
        (c) => hasLines(c) && lineNumber >= c.lineStart && lineNumber <= c.lineEnd,
      ),
    [comments],
  );

  /** This file's comments as ONE structured message for chat injection. */
  const formatFeedback = useCallback(
    (fileRef: string): string => formatReview([{ path: fileRef, comments }]),
    [comments],
  );

  const toggleReviewMode = useCallback(() => {
    setIsReviewMode((prev) => {
      if (prev) {
        // Exiting review mode — close popovers
        setActivePopoverLine(null);
        setEditingCommentId(null);
      }
      return !prev;
    });
  }, []);

  /** Reset review UI state on file switch.  Does NOT clear comments —
   *  they are the session's, or the hook's own file-change effect saves and restores
   *  them via sessionStorage.  Clearing here would race with the
   *  restore and wipe the user's work. */
  const resetReviewMode = useCallback(() => {
    setIsReviewMode(false);
    setActivePopoverLine(null);
    setEditingCommentId(null);
  }, []);

  /** Check if a comment has been "applied" — its target line content changed. */
  const isCommentApplied = useCallback(
    (comment: ReviewComment): boolean => {
      if (!hasLines(comment)) return false;
      const currentLine = contentLines[comment.lineStart - 1];
      // If line no longer exists or content differs → applied
      if (comment.originalLineContent) return currentLine === undefined || currentLine !== comment.originalLineContent;
      // a selection kept by the session has its text, not its whole first line
      // (its beginning, when it is long: canvasComments cuts it)
      const quote = comment.quote?.replace(/…$/, '');
      const lines = contentLines.slice(comment.lineStart - 1, comment.lineEnd).join('\n');
      // one made in the preview has the text as it is shown: without its markup, and a link's
      // address stands between its words
      const letters = (t: string) => t.replace(/\]\([^)]*\)/g, '').replace(/[^\p{L}\p{N}]+/gu, '');
      return !!quote && !lines.includes(quote) && !letters(lines).includes(letters(quote));
    },
    [contentLines],
  );

  return {
    isReviewMode,
    toggleReviewMode,
    resetReviewMode,
    comments,
    addComment,
    addSelectionComment,
    updateComment,
    removeComment,
    clearComments,
    getCommentForLine,
    formatFeedback,
    isCommentApplied,
    activePopoverLine,
    setActivePopoverLine,
    editingCommentId,
    setEditingCommentId,
  };
}
