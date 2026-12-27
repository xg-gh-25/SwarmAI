/**
 * SessionCommentsTray — in the bar of every file of a chat: how many comments on all its
 * files are not sent yet, the list of them, and Send, which puts them all into one message
 * (services/canvasComments). Comments whose message still waits are shown as going out, and
 * after the turn that read them what became of each (RoundComments).
 *
 * @exports SessionCommentsTray (default), useSendComments, useSayOutcome
 */
import { useCallback, useContext, useMemo } from 'react';
import { useTranslation } from 'react-i18next';
import { ToastContext } from '../../contexts/ToastContext';
import {
  byFile, clearCanvasComments, onPage, removeCanvasComment, sendCanvasComments, toReview, updateCanvasComment, useCanvasComments,
} from '../../services/canvasComments';
import type { InjectOutcome } from '../../pages/chat/injectChatInput';
import { CanvasChat, useCommentSession } from '../file-viewer/canvasChat';
import { useReview } from '../file-viewer/review/fileReview';
import ReviewCommentsTray, { type TrayComment } from './ReviewCommentsTray';
import RoundComments, { useRoundComments, useRoundWords } from './RoundComments';

/** Say what the chat did with the comments when the person may not see it: kept behind a
 *  draft, no chat input at all (a read-only tab), or a chat hidden by the full screen. */
export function useSayOutcome(chatHidden = false): (outcome: InjectOutcome) => InjectOutcome {
  const { t } = useTranslation();
  const toast = useContext(ToastContext);
  return useCallback((outcome) => {
    if (outcome === 'none') {
      toast?.addToast({ severity: 'warning', message: t('ui.ReviewCommentsTray.noChat'), autoDismiss: true });
    } else if (outcome === 'elsewhere') {
      toast?.addToast({ severity: 'warning', message: t('ui.ReviewCommentsTray.elsewhere') });
    } else if (outcome === 'appended') {
      toast?.addToast({ severity: 'info', message: t('ui.ReviewCommentsTray.appendedToDraft') });
    } else if (chatHidden) {
      toast?.addToast({ severity: 'success', message: t('ui.ReviewCommentsTray.sent') });
    }
    return outcome;
  }, [toast, t, chatHidden]);
}

/** Send the session's pending comments, or only `ids`, and say what happened. */
export function useSendComments(session: string | null, chatHidden = false): (ids?: string[]) => void {
  const say = useSayOutcome(chatHidden);
  const tabId = useContext(CanvasChat)?.tabId;
  return useCallback((ids) => {
    const outcome = session ? sendCanvasComments(session, ids, tabId) : 'none';
    if (typeof outcome === 'string') say(outcome); else void outcome.then(say);
  }, [session, say, tabId]);
}

export default function SessionCommentsTray({ className, chatHidden }: { className?: string; chatHidden?: boolean }) {
  const session = useCommentSession();
  const { pending, going, cutting } = useCanvasComments(session);
  const send = useSendComments(session, chatHidden);
  const comments = useMemo<TrayComment[]>(
    () => byFile(pending).flatMap((f) => {
      const marked = onPage(f.comments);
      return f.comments.map((c) => ({ ...toReview(c), file: f.path, ...(marked.includes(c) && { mark: marked.indexOf(c) + 1 }) }));
    }), [pending]);
  const { round, decideRest } = useRoundComments(session);
  const { words, short } = useRoundWords(round);
  const review = useReview();
  const gone = review?.gone ?? [];
  if (!session || pending.length + going.length + round.length + gone.length === 0) return null;
  return (
    <div className={className}>
      <ReviewCommentsTray
        comments={comments}
        going={going.length}
        busy={cutting}
        onUpdate={(id, text) => updateCanvasComment(session, id, text)}
        onRemove={(id) => removeCanvasComment(session, id)}
        onClearAll={() => clearCanvasComments(session)}
        onSendAll={() => send()}
        round={round.length + gone.length > 0 ? {
          words, short, onOpen: decideRest, ask: !!review?.listAsked, onAsked: review?.listShown,
          list: (onClose) => <RoundComments session={session} round={round} gone={gone} onClose={onClose} />,
        } : null}
      />
    </div>
  );
}
