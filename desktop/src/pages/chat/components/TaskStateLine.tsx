/**
 * One quiet line directly above the chat input: is the work the person asked for finished
 * (pages/chat/taskState, the same answer the tab header marks), and what goes on in the
 * background (BackgroundWork), whether or not a turn runs.
 *
 * - Its height is always kept, also with nothing to say, so the transcript and the input
 *   never move when it changes.
 * - A name goes to its thing by the way that exists: a question or an approval to its card,
 *   a Hive run to the tab's Canvas Runs. Of the things left only how many: the answer right
 *   above lists them (LeftList), under the same mark.
 * - Continue only when nothing on screen offers it already (the error card does).
 * - The state is silent where one of the tab's notices (TabNoticeBar) says the same
 *   (``says``), and while a turn runs (the transcript shows it live). The background work
 *   is not: a running agent is never out of sight.
 *
 * @exports TaskStateLine
 */
import type { ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useTabNotices, visibleNotices } from '../../../stores/tabNoticeStore';
import { openCanvasRuns } from '../../../utils/canvasRuns';
import { focusPrompt } from '../agentFocus';
import { taskStateLead, waitTitle } from '../taskStateText';
import type { TabTaskState } from '../useTaskStates';
import { tf } from '../tf';
import { BackgroundWork } from './BackgroundWork';
import { TabStatusIndicator, WARNING_TEXT } from './TabStatusIndicator';

interface TaskStateLineProps {
  task: TabTaskState | undefined;
  /** false: nothing can be sent now (the backend is away), so Continue is not offered */
  canSend: boolean;
  onContinue: () => void;
  /** stop the session's background agents (no turn runs, so the composer has no Stop) */
  onStopBackground: (tabId: string) => Promise<boolean>;
}

const LINK = 'min-w-0 truncate rounded-sm underline decoration-dotted underline-offset-2 cursor-pointer hover:decoration-solid '
  + 'focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary/50';
const ACTION = 'flex-shrink-0 ml-1.5 rounded-sm font-semibold text-[var(--color-text)] cursor-pointer hover:underline '
  + 'focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary/50';

export function TaskStateLine({ task, canSend, onContinue, onStopBackground }: TaskStateLineProps) {
  const { t } = useTranslation();
  const all = useTabNotices(task?.tabId ?? null);
  const state = task?.state;
  const said = !!state && visibleNotices(all, task.sessionId).some((n) => n.says === state.kind);
  const lead = state && !said ? taskStateLead(t, state) : '';

  let tone = 'text-[var(--color-text-muted)]';
  let mark: ReactNode = null;
  let names: ReactNode = null;
  let action: ReactNode = null;
  const background = task?.background ?? [];
  // the state that says only this: the background part says it, with its names and list
  const own = !!lead && state?.kind !== 'background';
  if (task && state && own) {
    const { tabId, sessionId } = task;
    mark = state.kind === 'finished'
      ? <span className="material-symbols-outlined icon-xs flex-shrink-0" aria-hidden="true">check</span>
      : <TabStatusIndicator state={state} decorative />;
    if (state.kind === 'waits_for_you') {
      tone = WARNING_TEXT;
      const { type, id } = state.what;
      const title = waitTitle(t, state);
      names = (
        <button type="button" className={LINK} title={title} data-testid="task-state-link"
          onClick={() => (type === 'run' ? openCanvasRuns({ tabId, sessionId }) : focusPrompt(id, sessionId))}>{title}</button>
      );
    } else if (state.kind === 'stopped_early' && state.offerContinue && canSend) {
      action = (
        <button type="button" className={ACTION} data-testid="task-state-continue" onClick={onContinue}>
          {tf(t, 'chat.taskState.continue', 'Continue')}
        </button>
      );
    }
  } else if (background.length > 0) {
    mark = <TabStatusIndicator state={{ kind: 'background', items: background }} decorative />;
  }
  const inTurn = state?.kind === 'running' || (state?.kind === 'waits_for_you' && state.what.type !== 'run');
  return (
    <div className="chat-gutter flex-shrink-0" data-testid="task-state-line"
      data-state={own ? state?.kind : background.length > 0 ? 'background' : undefined}>
      <div className={`chat-column relative h-6 flex items-center gap-1.5 px-1 text-small min-w-0 whitespace-nowrap ${tone}`}>
        {/* one width for every mark: the words start at the same place in every state */}
        {mark && <span className="w-3.5 flex-shrink-0 inline-flex items-center justify-center">{mark}</span>}
        {(own || background.length === 0) && (
          <span role="status" className="flex items-center min-w-0">
            <span className={names ? 'flex-shrink-0 whitespace-pre' : 'min-w-0 truncate'}>
              {own ? lead : ''}{names ? tf(t, 'chat.taskState.colon', ': ') : ''}
            </span>
            {names}
          </span>
        )}
        {action}
        {task && background.length > 0 && (
          <>
            {own && <span aria-hidden="true" className="flex-shrink-0 text-[var(--color-text-muted)]">·</span>}
            <BackgroundWork tabId={task.tabId} sessionId={task.sessionId} items={background} brief={own} inTurn={inTurn}
              onStopAll={() => onStopBackground(task.tabId)} />
          </>
        )}
      </div>
    </div>
  );
}
