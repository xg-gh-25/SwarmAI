/**
 * What goes on in the background of a chat (agents, commands, Hive runs), always on the
 * line above the input (TaskStateLine), with the same words whether or not a turn runs:
 * how many (Hive runs called that, apart from what runs here), the first two with how long they have run, and a list that opens above the
 * line, one row each, where one is brought into view or stopped by itself.
 *
 * - The list lies over the transcript: opening it moves nothing.
 * - ``brief``: the line says something else first; only the count is added to it.
 * - One agent or command is stopped by its CLI task id (chatService.stopTask): the reply
 *   and everything else go on. An agent whose id is not known (an older Hive) is stopped
 *   with the others, when no turn runs. A Hive run is stopped from its own card.
 *
 * @exports BackgroundWork
 */
import { Fragment, useCallback, useEffect, useId, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useEscape } from '../../../hooks/useLayer';
import { useNow } from '../../../hooks/useNow';
import { chatService } from '../../../services/chat';
import { useBackgroundAgents } from '../../../stores/backgroundAgentsStore';
import { openCanvasRuns } from '../../../utils/canvasRuns';
import { focusAgent } from '../agentFocus';
import { durationText } from '../durationText';
import type { TaskItem } from '../taskState';
import { backgroundCount, named } from '../taskStateText';
import { tf } from '../tf';
import { RUNNING_TEXT } from './TabStatusIndicator';

interface BackgroundWorkProps {
  tabId: string;
  sessionId?: string;
  items: TaskItem[];
  brief: boolean;
  /** a turn is in progress: the composer's own Stop ends it, so "all" is not offered here */
  inTurn: boolean;
  /** stop every background agent of the session (no turn runs) */
  onStopAll: () => Promise<boolean>;
}

const FOCUS = 'focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-primary/50';
const LINK = `rounded-sm underline decoration-dotted underline-offset-2 cursor-pointer hover:decoration-solid ${FOCUS}`;
const DIM = 'text-[var(--color-text-muted)]';

export function BackgroundWork({ tabId, sessionId, items, brief, inTurn, onStopAll }: BackgroundWorkProps) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const listId = useId();
  const now = useNow(items.some((i) => i.startedAt !== undefined));
  const { agents } = useBackgroundAgents(sessionId);
  const close = useCallback(() => setOpen(false), []);
  useEscape(open, close, root);
  useEffect(() => {
    if (!open) return undefined;
    const away = (e: PointerEvent) => { if (!root.current?.contains(e.target as Node)) close(); };
    document.addEventListener('pointerdown', away);
    return () => document.removeEventListener('pointerdown', away);
  }, [open, close]);

  const ran = (i: TaskItem) => (i.startedAt === undefined ? '' : durationText(t, (now - i.startedAt) / 1000));
  const show = (i: TaskItem) => { close(); if (i.type === 'run') openCanvasRuns({ tabId, sessionId }); else focusAgent(i.id, sessionId); };
  const shown = brief ? [] : named(items);
  const toggle = { type: 'button' as const, 'aria-expanded': open, 'aria-controls': open ? listId : undefined, onClick: () => setOpen((o) => !o) };
  const agentCount = items.filter((i) => i.type === 'agent').length;

  return (
    <div ref={root} data-testid="background-work" className={`flex items-center gap-1.5 min-w-0 ${RUNNING_TEXT}`}>
      {open && (
        <div id={listId} role="group" aria-label={tf(t, 'chat.background.title', 'In the background')} data-testid="background-list"
          className="absolute bottom-full left-0 right-0 mb-1 z-20 max-h-[calc(40*var(--app-vh))] overflow-y-auto rounded-lg border border-[var(--color-border)] bg-[var(--color-card)] py-1.5 shadow-[var(--shadow-overlay)] text-[12.5px]">
          {items.map((i) => {
            const agent = i.type === 'agent' ? agents.find((a) => a.toolUseId === i.id) : undefined;
            return (
              <Row key={`${i.type}:${i.id}`} item={i} ran={ran(i)} sessionId={sessionId}
                doing={i.type === 'run' ? tf(t, 'chat.background.run', 'Hive run')
                  : i.type === 'command' ? tf(t, 'chat.background.command', 'command') : agent?.lastTool ?? ''}
                taskId={i.type === 'command' ? i.id || undefined : agent?.taskId}
                onShow={i.type === 'command' ? undefined : () => show(i)}
                onStopAll={i.type === 'agent' && !inTurn ? onStopAll : undefined} />
            );
          })}
          {!inTurn && agentCount > 1 && (
            <div className="flex justify-end px-3 pt-1">
              <button type="button" data-testid="background-agents-stop" onClick={onStopAll}
                title={tf(t, 'chat.turn.stopBackgroundAgentsTitle', 'Stop the background agents (the conversation continues on your next message)')}
                className={`rounded-sm ${DIM} cursor-pointer hover:text-[var(--color-text)] ${FOCUS}`}>
                {tf(t, 'chat.taskState.stopAgents', 'Stop all agents')}
              </button>
            </div>
          )}
        </div>
      )}
      <button {...toggle} data-testid="background-count" className={`flex-shrink-0 rounded-sm cursor-pointer ${FOCUS}`}>
        <span role="status">{backgroundCount(t, items)}</span>
      </button>
      {shown.map((i) => (
        <Fragment key={`${i.type}:${i.id}`}>
          <span aria-hidden="true" className={`flex-shrink-0 ${DIM}`}>·</span>
          {i.type === 'command' ? <span className="min-w-0 truncate" title={i.title}>{i.title}</span> : (
            <button type="button" data-testid="task-state-link" title={i.title} onClick={() => show(i)} className={`min-w-0 truncate ${LINK}`}>{i.title}</button>
          )}
          {ran(i) && <span data-testid="background-time" className={`flex-shrink-0 tabular-nums ${DIM}`}>{ran(i)}</span>}
        </Fragment>
      ))}
      <button {...toggle} data-testid="background-toggle" aria-label={tf(t, 'chat.background.title', 'In the background')}
        className={`flex-shrink-0 inline-flex items-center rounded-sm cursor-pointer ${FOCUS}`}>
        <span className="material-symbols-outlined icon-sm" aria-hidden="true">{open ? 'expand_more' : 'expand_less'}</span>
      </button>
    </div>
  );
}

function Row({ item, ran, doing, taskId, sessionId, onShow, onStopAll }: {
  item: TaskItem; ran: string; doing: string; taskId?: string; sessionId?: string; onShow?: () => void; onStopAll?: () => Promise<boolean>;
}) {
  const { t } = useTranslation();
  const [stop, setStop] = useState<'no' | 'going' | 'failed'>('no');
  const canStop = item.type !== 'run' && !!sessionId && (!!taskId || !!onStopAll);
  const onStop = async () => {
    setStop('going');
    // the row goes when the CLI reports the end; a stop that did not take says so
    let ok = false;
    try {
      ok = taskId ? (await chatService.stopTask(sessionId!, taskId)).status === 'stopped' : await onStopAll!();
    } catch { ok = false; }
    if (!ok) setStop('failed');
  };
  const name = item.title || doing;
  return (
    <div data-testid="background-row" className="flex items-center gap-3 px-3 h-[34px] min-w-0">
      <span aria-hidden="true" className="w-2 h-2 rounded-full border-2 border-[var(--color-status-running)] flex-shrink-0" />
      <span className="text-[var(--color-text)] min-w-0 truncate" title={name}>{name}</span>
      <span className={`${DIM} font-mono text-[11.5px] truncate min-w-0 flex-1`}>{doing}</span>
      {ran && <span className={`${DIM} tabular-nums flex-shrink-0`}>{ran}</span>}
      {onShow && (
        <button type="button" data-testid="background-show" onClick={onShow} className={`flex-shrink-0 text-[var(--color-text-secondary)] ${LINK}`}>
          {item.type === 'run' ? tf(t, 'chat.background.open', 'Open') : tf(t, 'chat.background.show', 'Show')}
        </button>
      )}
      {canStop && (
        <button type="button" data-testid="background-stop" disabled={stop === 'going'} onClick={onStop}
          aria-label={tf(t, 'chat.background.stopNamed', 'Stop {{name}}', { name })}
          className={`flex-shrink-0 rounded-sm text-[var(--color-text-secondary)] cursor-pointer hover:text-[var(--color-text)] disabled:cursor-default disabled:opacity-60 ${FOCUS}`}>
          {stop === 'going' ? tf(t, 'chat.background.stopping', 'Stopping…')
            : stop === 'failed' ? tf(t, 'chat.background.stopFailed', 'Not stopped, try again') : tf(t, 'chat.background.stop', 'Stop')}
        </button>
      )}
    </div>
  );
}
