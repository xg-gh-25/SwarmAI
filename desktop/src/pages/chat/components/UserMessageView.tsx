/**
 * User message view component for the chat message area.
 *
 * Renders user messages as minimal text bubbles with a light background,
 * no avatar icon, and no timestamp. Implements 5-line truncation with
 * CSS `line-clamp-5` and a "Show more" / "Show less" expansion toggle.
 *
 * Supports queued message display: when `message.isQueued` is true,
 * renders a "Queued" badge with a cancel button, reduced opacity,
 * and a dashed left border to visually distinguish pending messages.
 *
 * Key exports:
 * - ``UserMessageView``       — Main component for rendering user messages
 * - ``UserMessageViewProps``   — Props interface accepting a Message object
 *
 * Steer (docs/design/2026-10-25-chat-steer-frontend.md §4): one line under the
 * bubble -- "Read after the current step" + Stop while ``message.steerWaiting``
 * (written into the running turn, not read yet) and Cancel, which takes it back
 * unless it was read meanwhile (2026-10-24-chat-steer.md D9), "Read during the turn" / "Read after the reply" from the row's own
 * ``metadata.steered``. A queued message names what it waits for
 * (``queuedReason`` question / permission), else keeps the plain label.
 *
 * The message's pictures are under its text; a click opens one in the Canvas, where it takes
 * comments (services/chatPictures).
 *
 * Overflow detection uses a ResizeObserver on the text container to
 * re-evaluate clamping when the chat area width changes (e.g., sidebar
 * toggle or window resize), satisfying Requirement 8.1.
 */
import { useState, useRef, useEffect, useCallback, useContext, useMemo } from 'react';
import clsx from 'clsx';
import { useTranslation } from 'react-i18next';
import { tf } from '../tf';
import type { Message } from '../../../types';
import MarkdownRenderer from '../../../components/common/MarkdownRenderer';
import { STOP_TURN_EVENT } from '../turnZones';
import { ChatTabContext } from '../chatTabContext';
import { RemoteContentContext } from '../remoteContentContext';
import { openPicture, picturesOf, type ChatPicture } from '../../../services/chatPictures';
// A long message is clamped at 5 lines. Tailwind requires static class names, so
// the threshold is the `line-clamp-5` class itself.

export interface UserMessageViewProps {
  message: Message;
  /** Cancels a message not read yet (queued, or Waiting in the running turn). */
  onCancelQueued?: () => void | Promise<void>;
  /** Re-send a message the backend never accepted (message.sendState === 'failed'). */
  onRetrySend?: () => void;
  /** The tab's session: the Waiting line's Stop link stops its turn. */
  sessionId?: string;
}

/** One picture of the message. A Hive's is on the Hive: only its name, or what this window
 *  sent itself, and nothing opens it here. */
function Picture({ picture }: { picture: ChatPicture }) {
  const { t } = useTranslation();
  const tabId = useContext(ChatTabContext);
  const remote = useContext(RemoteContentContext);
  const [gone, setGone] = useState(false);
  const { name, url, sha256 } = picture;
  const look = 'rounded-lg border border-[var(--color-border)] bg-[var(--color-bg)]';
  const shown = gone || (remote && sha256)
    ? <span className={clsx(look, 'block px-2 py-1 text-xs text-[var(--color-text-muted)] break-all')}>{name || t('ui.chatPictures.picture')}</span>
    : <img src={url} alt={name || t('ui.chatPictures.picture')} loading="lazy" decoding="async" onError={() => setGone(true)}
        className={clsx(look, 'block h-24 max-w-full object-contain')} />;
  if (gone || remote) return shown;
  return (
    <button type="button" className="chat-picture max-w-full" onClick={() => void openPicture(picture, tabId)} data-testid="chat-picture"
      title={t('ui.chatPictures.open')} aria-label={t('ui.chatPictures.openName', { name: name || t('ui.chatPictures.picture') })}>
      {shown}
    </button>
  );
}

/**
 * Renders a user message as a minimal text bubble.
 *
 * - Light background, no avatar, no timestamp (Requirements 1.1, 1.2)
 * - 5-line truncation with expand/collapse toggle (Requirements 1.3, 1.4, 1.5)
 * - ResizeObserver-based overflow re-evaluation (Requirement 8.1)
 * - Queued message badge with cancel button when isQueued is true
 */
export function UserMessageView({ message, onCancelQueued, onRetrySend, sessionId }: UserMessageViewProps) {
  const { t } = useTranslation();
  const [isExpanded, setIsExpanded] = useState(false);
  const [isClamped, setIsClamped] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const contentRef = useRef<HTMLDivElement>(null);
  const cancel = onCancelQueued && (async () => {
    setCancelling(true);
    try { await onCancelQueued(); } finally { setCancelling(false); }
  });

  /**
   * Checks whether the text container overflows beyond the clamped height.
   * Called on mount and whenever the container resizes (e.g., sidebar toggle).
   */
  const checkOverflow = useCallback(() => {
    const el = contentRef.current;
    if (!el) return;

    if (isExpanded) {
      // When expanded, keep isClamped as true since it was clamped before expanding.
      return;
    }

    // Use rAF to ensure the DOM has painted with line-clamp applied
    requestAnimationFrame(() => {
      if (!contentRef.current) return;
      setIsClamped(contentRef.current.scrollHeight > contentRef.current.clientHeight + 1);
    });
  }, [isExpanded]);

  useEffect(() => {
    const el = contentRef.current;
    if (!el) return;

    // Initial overflow check
    checkOverflow();

    // Observe resize to re-evaluate clamping (Requirement 8.1)
    const observer = new ResizeObserver(() => {
      checkOverflow();
    });
    observer.observe(el);

    return () => {
      observer.disconnect();
    };
  }, [checkOverflow]);

  // Extract text content blocks from the message
  const textBlocks = message.content.filter(
    (block): block is { type: 'text'; text: string } => block.type === 'text'
  );

  const pictures = useMemo(() => picturesOf(message.content), [message.content]);
  if (textBlocks.length + pictures.length === 0) {
    return null;
  }

  const combinedText = textBlocks.map((b) => b.text).join('\n');
  const steered = message.metadata?.steered;
  const waiting = !!message.steerWaiting && !steered && !message.isQueued;
  const queuedLabel = message.queuedReason === 'question'
    ? tf(t, 'chat.queued.afterQuestion', 'Queued — sends after you answer the question above')
    : message.queuedReason === 'permission'
      ? tf(t, 'chat.queued.afterPermission', 'Queued — sends after you decide the permission above')
      : tf(t, 'chat.queued.label', 'Queued — will send when ready');

  return (
    <div className="flex justify-end">
      <div
        className={clsx(
          'max-w-[75%]',
          message.isQueued && 'opacity-85'
        )}
      >
        <div
          className={clsx(
            'bg-[var(--color-user-bubble-bg)] border border-[var(--color-user-bubble-border)] rounded-[14px_14px_4px_14px] px-3.5 py-2.5 text-right',
            message.isQueued && 'border-l-2 border-l-[var(--color-text-muted)] border-dashed'
          )}
        >
          <div
            ref={contentRef}
            className={isExpanded ? 'text-left' : 'text-left line-clamp-5 overflow-hidden'}
          >
            <MarkdownRenderer content={combinedText} />
          </div>

          {pictures.length > 0 && (
            <div className={clsx('flex flex-wrap justify-end gap-1.5', combinedText && 'mt-2')}>
              {pictures.map((p, i) => <Picture key={`${i}:${p.url}`} picture={p} />)}
            </div>
          )}

          {isClamped && (
            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => setIsExpanded((prev) => !prev)}
                aria-expanded={isExpanded}
                className="mt-1 text-xs text-primary hover:text-primary-hover
                           cursor-pointer transition-colors"
              >
                {isExpanded ? t('ui.UserMessageView.showLess') : t('ui.UserMessageView.showMore')}
              </button>
            </div>
          )}
        </div>

        {/* A send the backend never accepted: say so, offer Retry */}
        {message.sendState === 'failed' && (
          <div className="flex items-center gap-1.5 mt-1 text-xs text-[var(--color-status-error)] justify-end" role="status">
            <span className="material-symbols-outlined icon-xs">error</span>
            <span>{tf(t, 'chat.unsent.label', 'Not sent')}</span>
            {onRetrySend && (
              <button
                type="button"
                onClick={onRetrySend}
                className="ml-1 underline hover:text-[var(--color-text)] transition-colors"
              >
                {tf(t, 'chat.unsent.retry', 'Retry')}
              </button>
            )}
          </div>
        )}

        {/* Queued message badge with cancel button */}
        {message.isQueued && (
          <div className="flex items-center gap-1.5 mt-1 text-xs text-[var(--color-text-muted)] justify-end">
            <span className="material-symbols-outlined icon-xs">schedule_send</span>
            <span>{queuedLabel}</span>
            {cancel && (
              <button
                onClick={cancel}
                disabled={cancelling}
                className="ml-2 hover:text-[var(--color-text)] transition-colors disabled:opacity-50"
                title={tf(t, 'chat.queued.cancel', 'Cancel queued message')}
              >
                <span className="material-symbols-outlined icon-sm">close</span>
              </button>
            )}
          </div>
        )}

        {/* Steer: written into the running turn, waiting for the current step */}
        {waiting && (
          <div className="flex items-center gap-1.5 mt-1 text-xs text-[var(--color-text-muted)] justify-end" role="status">
            <span className="material-symbols-outlined icon-xs">hourglass_top</span>
            <span>{tf(t, 'chat.steer.waiting', 'Read after the current step')}</span>
            {sessionId && (
              <button
                type="button"
                onClick={() => window.dispatchEvent(new CustomEvent(STOP_TURN_EVENT, { detail: { sessionId } }))}
                className="ml-1 underline hover:text-[var(--color-text)] transition-colors"
              >
                {tf(t, 'chat.steer.stopAndSend', 'Stop & send now')}
              </button>
            )}
            {cancel && (
              <button
                type="button"
                onClick={cancel}
                disabled={cancelling}
                className="ml-1 underline hover:text-[var(--color-text)] transition-colors disabled:opacity-50"
              >
                {tf(t, 'chat.steer.cancel', 'Cancel')}
              </button>
            )}
          </div>
        )}
        {(steered === 'during' || steered === 'after') && !message.isQueued && (
          <div className="flex items-center gap-1.5 mt-1 text-xs text-[var(--color-text-muted)] justify-end">
            <span className="material-symbols-outlined icon-xs">done</span>
            <span>{steered === 'during'
              ? tf(t, 'chat.steer.readDuring', 'Read during the turn')
              : tf(t, 'chat.steer.readAfter', 'Read after the reply')}</span>
          </div>
        )}
      </div>
    </div>
  );
}
