/**
 * One quiet line directly above the chat input: is the work the person asked for finished
 * (pages/chat/taskState, the same answer the tab header marks)?
 *
 * - Its height is always kept, also with nothing to say, so the transcript and the input
 *   never move when it changes.
 * - A name goes to its thing by the way that exists: a question or an approval to its card,
 *   an agent to its row, a Hive run to the tab's Canvas Runs. A background command has no
 *   place of its own: plain text. So is the first thing left of the asked work: the
 *   answer right above lists them all (LeftList).
 * - Continue only when nothing on screen offers it already (the error card does).
 * - Silent where one of the tab's notices (TabNoticeBar) says the same (``says``), and
 *   while a turn runs (the transcript shows it live).
 *
 * @exports TaskStateLine
 */
import { Fragment, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useTabNotices, visibleNotices } from '../../../stores/tabNoticeStore';
import { openCanvasRuns } from '../../../utils/canvasRuns';
import { focusAgent, focusPrompt } from '../agentFocus';
import type { TaskItem } from '../taskState';
import { named, taskStateLead, waitTitle } from '../taskStateText';
import { cutLine } from '../turnView';
import type { TabTaskState } from '../useTaskStates';
import { tf } from '../tf';
import { RUNNING_TEXT, TabStatusIndicator, WARNING_TEXT } from './TabStatusIndicator';

interface TaskStateLineProps {
  task: TabTaskState | undefined;
  /** false: nothing can be sent now (the backend is away), so Continue is not offered */
  canSend: boolean;
  onContinue: () => void;
  /** stop the session's background agents (no turn runs, so the composer has no Stop) */
  onStopBackground: (tabId: string) => void;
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
  if (task && state && lead) {
    const { tabId, sessionId } = task;
    const openRuns = () => openCanvasRuns({ tabId, sessionId });
    const link = (title: string, onClick: () => void) => (
      <button type="button" className={LINK} title={title} onClick={onClick} data-testid="task-state-link">{title}</button>
    );
    // Whatever the line says, agents that run with no turn can be stopped here. Next to
    // something the Stop does not touch (a Hive run) it names what it stops.
    const stopAgents = (items: TaskItem[]) => items.some((x) => x.type === 'agent') && (
      <button type="button" className={ACTION} data-testid="background-agents-stop" onClick={() => onStopBackground(tabId)}
        title={tf(t, 'chat.turn.stopBackgroundAgentsTitle', 'Stop the background agents (the conversation continues on your next message)')}>
        {state.kind === 'waits_for_you' || items.some((x) => x.type === 'run')
          ? tf(t, 'chat.taskState.stopAgents', 'Stop agents') : tf(t, 'chat.turn.stopBackgroundAgents', 'Stop')}
      </button>
    );
    mark = state.kind === 'finished'
      ? <span className="material-symbols-outlined icon-xs flex-shrink-0" aria-hidden="true">check</span>
      : <TabStatusIndicator state={state} decorative />;
    if (state.kind === 'waits_for_you') {
      tone = WARNING_TEXT;
      const { type, id } = state.what;
      names = link(waitTitle(t, state), type === 'run' ? openRuns : () => focusPrompt(id, sessionId));
      action = stopAgents(state.also ?? []);
    } else if (state.kind === 'background') {
      tone = RUNNING_TEXT;
      const shown = named(state.items);
      names = shown.map((x, i) => (
        <Fragment key={`${x.type}:${x.id}`}>
          {i > 0 && <span className="flex-shrink-0 whitespace-pre">{tf(t, 'chat.taskState.sep', ', ')}</span>}
          {x.type === 'command' ? <span className="min-w-0 truncate" title={x.title}>{x.title}</span>
            : link(x.title, x.type === 'run' ? openRuns : () => focusAgent(x.id, sessionId))}
        </Fragment>
      ));
      if (shown.length === 0) names = null;
      action = stopAgents(state.items);
    } else if (state.kind === 'left') {
      names = <span className="min-w-0 truncate" title={state.items[0]}>{cutLine(state.items[0])}</span>;
    } else if (state.kind === 'stopped_early' && state.offerContinue && canSend) {
      action = (
        <button type="button" className={ACTION} data-testid="task-state-continue" onClick={onContinue}>
          {tf(t, 'chat.taskState.continue', 'Continue')}
        </button>
      );
    }
  }
  return (
    <div className="chat-gutter flex-shrink-0" data-testid="task-state-line" data-state={lead ? state?.kind : undefined}>
      <div className={`chat-column h-6 flex items-center gap-1.5 px-1 text-small min-w-0 whitespace-nowrap ${tone}`}>
        {/* one width for every mark: the words start at the same place in every state */}
        {mark && <span className="w-3.5 flex-shrink-0 inline-flex items-center justify-center">{mark}</span>}
        <span role="status" className="flex items-center min-w-0">
          <span className={names ? 'flex-shrink-0 whitespace-pre' : 'min-w-0 truncate'}>
            {lead}{names ? tf(t, 'chat.taskState.colon', ': ') : ''}
          </span>
          {names}
        </span>
        {action}
      </div>
    </div>
  );
}
