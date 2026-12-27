/**
 * TodoRow — one ToDo of the person's list, or a finished one: a round that says "done", its
 * title, when it is due, and handing it to Swarm. Opened in place it shows everything it holds
 * (TodoFacts) with every action its state allows:
 *   open       hand to Swarm · do it in a chat · edit · done · cancel · delete, and back to
 *              pending once somebody works on it. While Swarm Out holds it, it cannot be handed
 *              over again (the backend refuses): back to pending first
 *   to confirm confirm · reopen · edit · delete (normally something to decide, not a row)
 *   finished   reopen · edit · delete
 */
import { useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import type { ToDo } from '../../../types/todo';
import { Ic } from '../../bots/kit';
import { draftChanged, todoDrafts, useTodoDraft } from './drafts';
import { TodoEdit } from './TodoEdit';
import { TodoFacts } from './TodoFacts';
import { Acts, Confirm, ErrorLine, focusFree } from './parts';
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
  const button = (s: TodoStep, label: string, look = 'btn-ghost') => (
    <button type="button" className={`btn-md ${look}`} disabled={busy} onClick={step(s)} data-testid={`todo-${s}`}>{label}</button>
  );
  return (
    <div className="ny-todo" data-open={open || undefined} data-finished={finished || undefined} data-id={todo.id} data-testid="todo-row">
      <div className="ny-todo-line">
        {isSettled(status) ? <span className="ny-round" data-done={status === 'Completed' || undefined} data-asks={!finished || undefined} aria-hidden>{finished && <Ic n={status === 'Completed' ? 'check' : 'close'} />}</span> : (
          <button type="button" className="ny-round" disabled={busy} onClick={step('done')} data-testid="todo-round"
            title={t('ui.NeedsPage.markDone')} aria-label={t('ui.NeedsPage.markDoneLabel', { title: todo.title })} />
        )}
        <button ref={title} type="button" className="ny-todo-title text-left" aria-expanded={open} onClick={onToggle} data-testid="todo-title">
          <span>{todo.title}</span>
          {side && <small data-late={late === 'late' || late === 'soon' || undefined}>{side}</small>}
        </button>
        {/* not while something in it is not saved: Swarm would get what is stored */}
        {!isSettled(status) && !withSwarmOut(todo) && !open && !unsaved && (
          <button type="button" className="btn-sm btn-ghost" disabled={busy} onClick={() => hand.toSwarm(todo)} data-testid="todo-hand"
            aria-label={t('ui.NeedsPage.toSwarmLabel', { title: todo.title })}>{t('ui.NeedsPage.toSwarm')}</button>
        )}
      </div>
      {error && <ErrorLine error={error} testid="todo-error" />}
      {open && (draft ? <TodoEdit todo={todo} onDone={() => title.current?.focus()} /> : (
        <div className="ny-todo-body" data-testid="todo-body">
          <TodoFacts todo={todo} part={part} />
          <Acts>
            {!isSettled(status) && !withSwarmOut(todo) && <button type="button" className="btn-md btn-primary" disabled={busy} onClick={() => hand.toSwarm(todo)} data-testid="todo-hand-open">{t('ui.NeedsPage.toSwarm')}</button>}
            {canDoInTab(todo) && <button type="button" className="btn-md btn-secondary" disabled={busy} onClick={() => hand.toChat(todo)} title={t('ui.NeedsPage.toChatHint')} data-testid="todo-chat">{t('ui.NeedsPage.toChat')}</button>}
            {status === 'To Confirm' && button('confirm', t(`ui.NeedsPage.confirm_${waitOf(todo)}`), 'btn-primary')}
            {isSettled(status) && button('reopen', t('ui.NeedsPage.reopen'), 'btn-secondary')}
            {status === 'In Progress' && button('back', t('ui.NeedsPage.back'), 'btn-secondary')}
            <button type="button" className="btn-md btn-ghost" disabled={busy} onClick={() => todoDrafts.start(todo)} data-testid="todo-edit-open">{t('common.button.edit')}</button>
            {!isSettled(status) && <>{button('done', t('ui.NeedsPage.markDone'))}{button('cancel', t('ui.NeedsPage.cancelIt'))}</>}
            <button type="button" className="btn-md btn-ghost" disabled={busy || deleting} onClick={() => setDeleting(true)} data-testid="todo-delete">{t('common.button.delete')}</button>
          </Acts>
          {deleting && <Confirm testid="todo-delete" what={t('common.button.delete')} consequence={t('ui.NeedsPage.deleteConfirm')} busy={busy} onCancel={() => setDeleting(false)} onConfirm={step('delete')} />}
        </div>
      ))}
    </div>
  );
}
