/**
 * useTodos — the person's own list: what is read, and every change to a ToDo.
 *
 * One read (overlayQuery.todo): the active ToDos, and what was finished in the last 30 days;
 * all that ever was finished is read only once asked for. A change is written first, then put
 * into what is held here (so the row moves at once), then read again. A change of a ToDo that
 * waits for the person's confirmation is also read again in the queue of things to decide.
 *
 * Each closing goes through its own route (mark-handled, mark-cancelled, retreat, confirm,
 * reopen), never through an edit of `status`: they keep the backend's rules of a ToDo's life.
 *
 * @exports useTodoRows, useTodoActs, keepTodo, TodoStep
 */
import { useCallback, useMemo, useState } from 'react';
import { useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import type { ToDo } from '../../../types/todo';
import { todosService } from '../../../services/todos';
import { isApiError } from '../../../services/api';
import { invalidateOverlay, overlayQuery, TODO_DEFAULT_DAYS, TODO_FETCH_CAP } from '../../layout/overlayQueries';
import { deriveStatus, isDone, mergeRows, settledWithin } from './todo';

type Read = Awaited<ReturnType<ReturnType<typeof overlayQuery.todo>['queryFn']>>;

/** Put a ToDo as it now is into every read held here, or take it out (null). */
export function keepTodo(qc: QueryClient, id: string, now: ToDo | null): void {
  qc.setQueriesData<Read>({ queryKey: ['overlay', 'todo'] }, (d) => {
    if (!d) return d;
    const others = (rows: ToDo[]) => rows.filter((x) => x.id !== id);
    if (!now) return { list: others(d.list), history: others(d.history) };
    const at = d.list.findIndex((x) => x.id === id);
    return { list: at < 0 ? [now, ...d.list] : d.list.map((x) => (x.id === id ? now : x)), history: others(d.history) };
  });
}

/** `all`: everything that was ever finished, not only the last 30 days. */
export function useTodoRows(all: boolean) {
  const q = useQuery(overlayQuery.todo(TODO_DEFAULT_DAYS));
  const older = useQuery({ ...overlayQuery.todo(null), enabled: all });
  const rows = useMemo(() => (q.data ? mergeRows(q.data.list, q.data.history) : []), [q.data]);
  const every = useMemo(() => (all && older.data ? mergeRows(older.data.list, older.data.history) : null), [all, older.data]);
  const finished = useMemo(() => settledWithin((every ?? rows).filter(isDone), every ? null : TODO_DEFAULT_DAYS), [every, rows]);
  const held = all && older.data ? older.data : q.data;
  return {
    rows,
    open: useMemo(() => rows.filter((r) => !isDone(r)), [rows]),
    finished,
    read: !!q.data,
    /** why nothing is shown: the read failed and none is held */
    failed: q.isError && !q.data ? q.error : null,
    retry: () => { void q.refetch(); },
    olderState: !all ? 'not asked' as const : older.data ? 'read' as const : older.isError ? 'failed' as const : 'reading' as const,
    retryOlder: () => { void older.refetch(); },
    /** a read ended at its limit: the rest is not listed */
    cut: !!held && (held.list.length >= TODO_FETCH_CAP || held.history.length >= TODO_FETCH_CAP),
  };
}

export type TodoStep = 'done' | 'cancel' | 'back' | 'reopen' | 'confirm' | 'delete';

const CALL: Record<TodoStep, (t: ToDo) => Promise<ToDo | void>> = {
  done: (t) => todosService.markHandled(t.id),
  cancel: (t) => todosService.markCancelled(t.id),
  back: (t) => todosService.retreat(t.id),
  reopen: (t) => todosService.reopen(t.id),
  confirm: (t) => todosService.confirm(t.id),
  delete: (t) => todosService.delete(t.id),
};

export interface TodoActs {
  /** the ToDo a change is being written for */
  busy: string | null;
  /** the last change that was refused, and why ('' when the backend did not say) */
  error: { id: string; why: string } | null;
  /** True once it was written. */
  act: (t: ToDo, step: TodoStep) => Promise<boolean>;
}

export function useTodoActs(): TodoActs {
  const qc = useQueryClient();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<TodoActs['error']>(null);
  const act = useCallback(async (t: ToDo, step: TodoStep) => {
    setBusy(t.id);
    setError(null);
    const waited = deriveStatus(t) === 'To Confirm';
    try {
      const now = await CALL[step](t);
      const at = new Date().toISOString();
      // the two closing routes answer without the ToDo
      keepTodo(qc, t.id, step === 'delete' ? null
        : now ?? { ...t, status: step === 'done' ? 'handled' : 'cancelled', completedAt: at, updatedAt: at });
      return true;
    } catch (e) {
      setError({ id: t.id, why: isApiError(e) && e.statusCode < 500 ? e.message : '' });
      return false;
    } finally {
      setBusy(null);
      // after a refusal too: it says what the ToDo really is
      void invalidateOverlay(qc, 'todo');
      if (waited) void invalidateOverlay(qc, 'needs-you');
    }
  }, [qc]);
  return { busy, error, act };
}
