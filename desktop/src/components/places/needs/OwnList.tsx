/**
 * OwnList — what the person wrote down for themselves (their ToDos still open), in one card
 * with the field that adds to it. A line typed and Enter, or "write it down", makes one, with the priority medium; the line is free again at once, and one that
 * could not be written comes back: into the line when it is empty, else under it with a way to
 * try again. A row opens in place (TodoRow), one at a time.
 *
 * Order: todo.orderOpen, the first FIRST of them until all are asked for. What was typed since
 * the page was opened stays last, right above the line, so it is seen to be there. A ToDo that
 * waits for the person's confirmation is something to decide (NeedsPage) and not listed here;
 * `elsewhere` holds those the queue lists.
 *
 * After "done" there is a way back in one line, because the round is easy to hit by mistake.
 */
import { useMemo, useRef, useState, type KeyboardEvent, type RefObject } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import type { ToDo } from '../../../types/todo';
import { todosService } from '../../../services/todos';
import { isApiError } from '../../../services/api';
import { invalidateOverlay, TODO_FETCH_CAP } from '../../layout/overlayQueries';
import { OverlayError, OverlayLoading } from '../../layout/OverlayState';
import { clearOnEscape, reasonOf } from '../../bots/kit';
import { Act, Go, Icon, Section } from '../../look';
import { ErrorLine, focusFree, useGoTo } from './parts';
import { TodoRow, type HandOver } from './TodoRow';
import { keepTodo, type TodoActs, type TodoStep, type useTodoRows } from './useTodos';
import { orderOpen } from './todo';

const FIRST = 12;

export function OwnList({ todos, acts, hand, elsewhere, lineRef }: {
  todos: ReturnType<typeof useTodoRows>; acts: TodoActs; hand: HandOver; elsewhere: ReadonlySet<string>;
  lineRef: RefObject<HTMLInputElement | null>;
}) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [line, setLine] = useState('');
  const lineNow = useRef(line);
  lineNow.current = line;
  const [lost, setLost] = useState<Array<{ text: string; why: string }>>([]);
  const [typed, setTyped] = useState<string[]>([]);
  const [openId, setOpen] = useState<string | null>(null);
  const [all, setAll] = useState(false);
  const [undo, setUndo] = useState<ToDo | null>(null);
  const [already, setAlready] = useState<string | null>(null);
  const [undoing, setUndoing] = useState<string | null>(null);
  const root = useRef<HTMLElement>(null);
  const go = useGoTo(root);
  const goRow = (id: string) => go(`[data-id="${CSS.escape(id)}"] [data-testid="todo-title"]`);

  const rows = useMemo(() => orderOpen(todos.open.filter((x) => !elsewhere.has(x.id))), [todos.open, elsewhere]);
  const mine = new Set(typed);
  const others = rows.filter((x) => !mine.has(x.id));
  // the one that is open stays in sight wherever it would be
  const shown = [...others.filter((x, i) => all || i < FIRST || x.id === openId), ...typed.flatMap((id) => rows.filter((x) => x.id === id))];

  const write = async (text: string) => {
    try {
      const made = await todosService.create({ workspaceId: 'swarmws', title: text, priority: 'medium', owner: 'person', sourceType: 'manual' });
      // the backend answers with the open one of the same name instead of making a second
      setAlready(todos.rows.some((x) => x.id === made.id) ? made.title : null);
      setTyped((ids) => (ids.includes(made.id) ? ids : [...ids, made.id]));
      keepTodo(qc, made.id, made);
      void invalidateOverlay(qc, 'todo');
    } catch (e) {
      const why = isApiError(e) && e.statusCode === 422 && text.length > 500 ? t('ui.NeedsPage.tooLong') : reasonOf(e);
      // back in the line when nothing else was typed there meanwhile (its reason stays under it)
      const free = lineNow.current === '';
      if (free) { setLine(text); lineNow.current = text; }
      setLost((l) => [...l.filter((x) => x.text && x.text !== text), { text: free ? '' : text, why }]);
    }
  };
  const writeLine = () => {
    const text = line.trim();
    if (!text) return;
    setLine('');
    lineNow.current = '';
    setAlready(null);
    setLost((l) => l.filter((x) => x.text));
    void write(text);
  };
  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    // Enter that picks a word of an input method is not the end of the line
    if (e.key === 'Enter' && !e.nativeEvent.isComposing && e.keyCode !== 229) {
      e.preventDefault();
      writeLine();
      return;
    }
    clearOnEscape(line, setLine)(e);
  };

  const onStep = (todo: ToDo, step: TodoStep) => {
    const next = shown[shown.findIndex((x) => x.id === todo.id) + 1] ?? shown[shown.findIndex((x) => x.id === todo.id) - 1];
    void acts.act(todo, step).then((ok) => {
      if (!ok) return;
      setAlready(null);
      setUndoing(null);
      setUndo(step === 'done' ? todo : null);
      if (step === 'back' || step === 'reopen') return;
      // the row left with the focus in it: on to the one after it, else the line
      if (!focusFree(root.current?.querySelector(`[data-id="${CSS.escape(todo.id)}"]`))) return;
      const to = next && root.current?.querySelector<HTMLElement>(`[data-id="${CSS.escape(next.id)}"] [data-testid="todo-title"]`);
      (to ?? root.current?.querySelector<HTMLElement>('[data-testid="todo-line"]'))?.focus();
    });
  };

  /** Open again as it was: whoever worked on it still does, or it could be handed over a second
   *  time. What it waited for is gone with the reopening (the backend's rule, so the same fact
   *  does not close it again): then the button says "reopen". */
  const takeBack = (x: ToDo) => {
    setUndoing(x.id);
    void acts.act({ ...x, status: 'handled' }, 'reopen').then(async (ok) => {
      if (!ok) return;
      setUndo(null);
      setUndoing(null);
      if (focusFree(root.current?.querySelector('[data-testid="todo-said"]'))) goRow(x.id);
      if (!x.dispatchedTabLabel) return;
      try { keepTodo(qc, x.id, await todosService.dispatch(x.id, x.dispatchedTabLabel, x.dispatchedSessionId ?? undefined)); } catch { /* open again, only not marked as with anybody */ }
      void invalidateOverlay(qc, 'todo');
    });
  };

  const said = already ? t('ui.NeedsPage.already', { title: already }) : undo && t('ui.NeedsPage.saidDone', { title: undo.title });
  const status = isApiError(todos.failed) && todos.failed.statusCode < 500 ? todos.failed.statusCode : null;
  return (
    <section ref={root} className="ny-own" aria-labelledby="ny-own-title" data-testid="own-list">
      <Section icon="edit_note" hue={0} title={<span id="ny-own-title">{t('ui.NeedsPage.own')}</span>} count={rows.length || undefined} />
      <div className="lk-card ny-own-card">
        {todos.failed != null ? (
          <OverlayError compact className="m-3" testid="todo-load-error" retryTestid="todo-load-retry" onRetry={todos.retry}
            message={status ? t('ui.NeedsPage.ownRefused', { status }) : t('ui.NeedsPage.ownUnread')} />
        ) : !todos.read ? <OverlayLoading testid="todo-loading" /> : (
          <>
            {rows.length === 0 && <p className="pl-quiet ny-own-say" data-testid="todo-none">{t('ui.NeedsPage.ownNone')}</p>}
            {shown.map((x) => (
              <TodoRow key={x.id} todo={x} part="own" open={x.id === openId} onToggle={() => setOpen(x.id === openId ? null : x.id)} acts={acts} onStep={onStep} hand={hand} />
            ))}
            {!all && others.length > FIRST && (
              <div className="ny-more"><Go down onClick={() => { const at = others.find((x) => !shown.includes(x)); if (at) goRow(at.id); setAll(true); }} data-testid="todo-all">{t('ui.NeedsPage.ownAll', { count: rows.length })}</Go></div>
            )}
            {todos.cut && <p className="pl-quiet ny-own-say" data-testid="todo-cut">{t('ui.NeedsPage.ownCut', { cap: TODO_FETCH_CAP })}</p>}
          </>
        )}
        <div className="ny-line">
          <label>
            <Icon n="add" />
            <input ref={lineRef} value={line} onChange={(e) => setLine(e.target.value)} onKeyDown={onKeyDown} placeholder={t('ui.NeedsPage.lineHint')}
              aria-label={t('ui.NeedsPage.lineLabel')} data-testid="todo-line" />
          </label>
          {/* with nothing typed it leads to the field */}
          <Act small onClick={() => { writeLine(); lineRef.current?.focus(); }} data-testid="todo-write">{t('ui.NeedsPage.write')}</Act>
        </div>
        {lost.map((x) => (
          <p key={x.text} className="bt-note ny-own-say" data-tone="error" role="alert" data-testid="todo-lost">
            {x.text ? t('ui.NeedsPage.lost', { title: x.text }) : t('ui.NeedsPage.lostLine')} {x.why}{' '}
            {x.text && <Act small icon="refresh" onClick={() => { setLost((l) => l.filter((y) => y !== x)); void write(x.text); }} data-testid="todo-lost-retry">{t('common.button.retry')}</Act>}
          </p>
        ))}
      </div>
      <div className="ny-said" role="status" data-testid="todo-said">
        {said && <p><span title={said}>{said}</span>
          {!already && undo && <Act small icon="undo" disabled={acts.busy === undo.id} onClick={() => takeBack(undo)} data-testid="todo-undo"
            title={undo.doneWhen ? t('ui.NeedsPage.reopenHint') : undefined}>{t(undo.doneWhen ? 'ui.NeedsPage.reopen' : 'ui.NeedsPage.undo')}</Act>}
          <Act small icon="close" onClick={() => { setAlready(null); setUndo(null); }} data-testid="todo-said-close"
            title={t('common.button.close')} aria-label={t('common.button.close')} /></p>}
        {undo && undoing === undo.id && <ErrorLine error={acts.error?.id === undo.id ? `${t('ui.NeedsPage.errStep')} ${acts.error.why}`.trim() : ''} testid="todo-undo-error" />}
      </div>
    </section>
  );
}
