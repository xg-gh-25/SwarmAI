/**
 * TodoRow — one ToDo of the person's list, or a finished one: a round that says "done", its
 * title and when it is due (a finished one: how it ended, and a way to open it again). Opened in
 * place it shows everything it holds (TodoFacts) with every action its state allows:
 *   open       hand to Swarm · do it in a chat · edit · done · cancel · delete, and back to
 *              pending once somebody works on it. While Swarm Out holds it, it cannot be handed
 *              over again (the backend refuses): back to pending first
 *   to confirm confirm · reopen · edit · delete (normally something to decide, not a row)
 *   finished   reopen · edit · delete
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { ToDo } from '../../../types/todo';
import { Act, Chevron, Icon } from '../../look';
import { draftChanged, todoDrafts, useTodoDraft } from './drafts';
import { TodoEdit } from './TodoEdit';
import { TodoFacts } from './TodoFacts';
import { Confirm, ErrorLine, focusFree, once } from './parts';
import type { TodoActs, TodoStep } from './useTodos';
import { canDoInTab, deriveStatus, dueDay, dueState, isDone, isSettled, waitOf, withSwarmOut } from './todo';

export interface HandOver {
  /** To Swarm, which decides where it runs. */
  toSwarm: (t: ToDo) => void;
  /** Into a chat, with everything it holds, not sent. */
  toChat: (t: ToDo) => void;
}

export function TodoRow({ todo, part, open, onToggle, acts, onStep, hand }: {
  todo: ToDo; part: string; open: boolean; onToggle: () => void; acts: TodoActs;
  /** what a step does here (the list takes care of what comes after it) */
  onStep: (t: ToDo, step: TodoStep) => void;
  hand: HandOver;
}) {
  const { t, i18n } = useTranslation();
  const draft = useTodoDraft(todo.id);
  const unsaved = !!draft && draftChanged(draft);
  const [deleting, setDeleting] = useState(false);
  const title = useRef<HTMLButtonElement>(null);
  const status = deriveStatus(todo);
  const finished = isDone(todo);
  const busy = acts.busy === todo.id;
  // a button that is off, or gone with what it did, drops the focus: the row keeps it
  const wasBusy = useRef(false);
  useEffect(() => {
    if (wasBusy.current && !busy && focusFree()) title.current?.focus();
    wasBusy.current = busy;
  }, [busy]);
  const error = acts.error?.id === todo.id ? `${t('ui.NeedsPage.errStep')} ${acts.error.why}`.trim() : '';
  const day = dueDay(todo);
  const [y, m, d] = day.split('-').map(Number);
  const onDay = day && (new Date(y, m - 1, d).toLocaleDateString(i18n.language,
    { month: 'short', day: 'numeric', ...(y !== new Date().getFullYear() ? { year: 'numeric' } : {}) }));
  const late = finished ? null : dueState(todo);
  const side = [
    todo.priority === 'high' && !finished && t('ui.NeedsPage.priorityHigh'),
    onDay && !finished && t(late === 'late' ? 'ui.NeedsPage.overdue' : 'ui.NeedsPage.dueBy', { day: onDay }),
    status === 'In Progress' && (withSwarmOut(todo) ? t('ui.NeedsPage.withSwarm') : todo.dispatchedTabLabel ? t('ui.NeedsPage.inTab', { tab: todo.dispatchedTabLabel }) : t('ui.NeedsPage.inChat')),
    status === 'To Confirm' && t('ui.NeedsPage.toConfirm'), status === 'Completed' && t('ui.NeedsPage.isDone'), status === 'Cancelled' && t('ui.NeedsPage.isCancelled'),
    unsaved && !open && t('ui.NeedsPage.unsaved'),
  ].filter(Boolean).join(' · ');
  const step = (s: TodoStep) => () => onStep(todo, s);
  const button = (s: TodoStep, icon: string, label: string, main = false) => (
    <Act small main={main} icon={icon} disabled={busy} onClick={once(step(s))} data-testid={`todo-${s}`}>{label}</Act>
  );
  const [mark, hue] = !finished ? ['help', 'soon'] as const : status === 'Completed' ? ['check', 1] as const : ['close', 5] as const;
  return (
    <div className="lk-open ny-todo" data-open={open || undefined} data-finished={finished || undefined} data-id={todo.id} data-testid="todo-row">
      <div className="ny-todo-line">
        {isSettled(status) ? <span className="lk-mark" data-hue={hue}><Icon n={mark} size="xs" /></span> : (
          <button type="button" className="ny-round" disabled={busy} onClick={once(step('done'))} data-testid="todo-round"
            title={t('ui.NeedsPage.markDone')} aria-label={t('ui.NeedsPage.markDoneLabel', { title: todo.title })}><Icon n="check" size="xs" /></button>
        )}
        <button ref={title} type="button" className="lk-row text-left" aria-expanded={open} onClick={onToggle} data-testid="todo-title">
          <span className="lk-say"><span className={open ? undefined : 'lk-cut2'}>{todo.title}</span>
            {side && <small data-late={late === 'late' || late === 'soon' || undefined}>{side}</small>}</span><Chevron down />
        </button>
        {finished && !open && button('reopen', 'undo', t('ui.NeedsPage.reopen'))}
      </div>
      {error && <ErrorLine error={error} testid="todo-error" />}
      {open && (
        <div className="ny-todo-body">
          {draft ? <TodoEdit todo={todo} onDone={() => title.current?.focus()} /> : (
            <div data-testid="todo-body">
              <TodoFacts todo={todo} part={part} />
              <div className="lk-acts">
                {!isSettled(status) && !withSwarmOut(todo) && <Act small icon="bolt" disabled={busy} onClick={once(() => hand.toSwarm(todo))} data-testid="todo-hand-open">{t('ui.NeedsPage.toSwarm')}</Act>}
                {canDoInTab(todo) && <Act small icon="forum" disabled={busy} onClick={once(() => hand.toChat(todo))} title={t('ui.NeedsPage.toChatHint')} data-testid="todo-chat">{t('ui.NeedsPage.toChat')}</Act>}
                {status === 'To Confirm' && button('confirm', 'check', t(`ui.NeedsPage.confirm_${waitOf(todo)}`), true)}
                {isSettled(status) && button('reopen', 'undo', t('ui.NeedsPage.reopen'))}
                {status === 'In Progress' && button('back', 'undo', t('ui.NeedsPage.back'))}
                <Act small icon="edit" disabled={busy} onClick={() => todoDrafts.start(todo)} data-testid="todo-edit-open">{t('common.button.edit')}</Act>
                {!isSettled(status) && <>{button('done', 'check', t('ui.NeedsPage.markDone'))}{button('cancel', 'close', t('ui.NeedsPage.cancelIt'))}</>}
                <Act small icon="delete" disabled={busy || deleting} onClick={() => setDeleting(true)} data-testid="todo-delete">{t('common.button.delete')}</Act>
              </div>
              {deleting && <Confirm testid="todo-delete" what={t('common.button.delete')} consequence={t('ui.NeedsPage.deleteConfirm')} busy={busy} onCancel={() => setDeleting(false)} onConfirm={step('delete')} />}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
