/**
 * TodoEdit — a ToDo changed in its own row: title, priority, due date, description, next step,
 * files. Files are added and removed at once; the rest is a draft (./drafts) until Save, which
 * reads the ToDo again and writes only what was changed, the next step into the work packet as
 * it is stored then. What somebody else changed meanwhile in the same field is said first; Save
 * again replaces it. What is typed while a save runs stays in the form. Escape leaves the form while nothing in it was changed;
 * after that only its buttons do.
 */
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import type { Priority, ToDo, ToDoAttachment, ToDoUpdateRequest } from '../../../types/todo';
import { todosService } from '../../../services/todos';
import { invalidateOverlay, overlayQuery, TODO_DEFAULT_DAYS } from '../../layout/overlayQueries';
import { reasonOf } from '../../bots/kit';
import { attachmentsQuery } from './attachments';
import { clashes, draftChanged, todoDrafts, useTodoDraft, type TodoFields } from './drafts';
import { keepTodo } from './useTodos';
import { Acts, ErrorLine, focusFree } from './parts';
import { deriveStatus, endOfDay, mergeRows, mergeWorkPacket } from './todo';

const LABEL = { title: 'ui.NeedsPage.title', priority: 'ui.NeedsPage.priority', due: 'ui.NeedsPage.due', description: 'common.label.description', next: 'ui.NeedsPage.nextStep' } as const;
const PRIORITIES = ['high', 'medium', 'low'] as const;

export function TodoEdit({ todo, onDone }: { todo: ToDo; onDone: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const draft = useTodoDraft(todo.id);
  const [busy, setBusy] = useState<'save' | 'files' | null>(null);
  const form = useRef<HTMLFormElement>(null);
  const [error, setError] = useState('');
  const files = useQuery(attachmentsQuery(todo.id)).data ?? [];
  const pick = useRef<HTMLInputElement>(null);
  const title = useRef<HTMLTextAreaElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  // not out of a field that is being typed in (a draft comes back with the page)
  useEffect(() => todoDrafts.show(todo.id), [todo.id]);
  useEffect(() => { todoDrafts.follow(todo); }, [todo]);
  useEffect(() => { if (!document.activeElement?.matches('input, textarea')) title.current?.focus(); }, []);

  if (!draft) return null;
  const { was, now } = draft;
  const set = <K extends keyof TodoFields>(k: K) => (v: TodoFields[K]) => todoDrafts.change(todo.id, { [k]: v });
  const cancelIt = () => { if (busy !== 'save') { todoDrafts.end(todo.id); onDone(); } };
  const setFiles = (f: (rows: ToDoAttachment[]) => ToDoAttachment[]) =>
    qc.setQueryData<ToDoAttachment[]>(attachmentsQuery(todo.id).queryKey, (rows) => f(rows ?? []));

  const add = async (chosen: FileList | null) => {
    if (!chosen?.length) return;
    setBusy('files');
    setError('');
    const lost: string[] = [];
    for (const f of Array.from(chosen)) {
      try { const row = await todosService.uploadAttachment(todo.id, f); setFiles((rows) => [row, ...rows]); } catch { lost.push(f.name); }
    }
    if (lost.length) setError(t('ui.NeedsPage.errUpload', { names: lost.join(', ') }));
    setBusy(null);
    if (pick.current) pick.current.value = '';
  };
  const remove = async (a: ToDoAttachment) => {
    setError('');
    try { await todosService.deleteAttachment(todo.id, a.id); setFiles((rows) => rows.filter((x) => x.id !== a.id)); } catch { setError(t('ui.NeedsPage.errRemove', { name: a.filename })); }
  };
  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (busy) return;
    if (!now.title.trim()) { setError(t('ui.NeedsPage.errTitle')); title.current?.focus(); return; }
    setBusy('save');
    setError('');
    try {
      const change: ToDoUpdateRequest = {
        ...(now.title !== was.title ? { title: now.title.trim() } : {}),
        // one saved long ago without a priority keeps none until one is chosen: none is refused
        ...(now.priority !== was.priority ? { priority: now.priority } : {}),
        ...(now.due !== was.due ? { dueDate: now.due ? endOfDay(now.due) : null } : {}),
        ...(now.description !== was.description ? { description: now.description.trim() } : {}),
      };
      const read = await qc.fetchQuery({ ...overlayQuery.todo(TODO_DEFAULT_DAYS), staleTime: 0 });
      const stored = mergeRows(read.list, read.history).find((x) => x.id === todo.id) ?? todo;
      const theirs = clashes(draft, stored);
      if (theirs.length) {
        todoDrafts.follow(stored, true);
        setError(t('ui.NeedsPage.changedMeanwhile', { what: theirs.map(([k, v]) => `${t(LABEL[k])}: ${k === 'priority' ? t(`ui.NeedsPage.priority_${v}`) : v || '—'}`).join(' · ') }));
        setBusy(null);
        return;
      }
      if (now.next !== was.next) {
        change.linkedContext = mergeWorkPacket(stored.linkedContext, { next_step: now.next.trim() });
      }
      if (Object.keys(change).length) {
        keepTodo(qc, todo.id, await todosService.update(todo.id, change));
        void invalidateOverlay(qc, 'todo');
        // one waiting for a confirmation is named in the queue too
        if (deriveStatus(todo) === 'To Confirm') void invalidateOverlay(qc, 'needs-you');
      }
      // only from here: the person may already be typing somewhere else
      const here = focusFree(form.current);
      if (todoDrafts.saved(todo.id, now)) { if (here) onDone(); } else setBusy(null);
    } catch (err) {
      setError(`${t('ui.NeedsPage.errSave')} ${reasonOf(err)}`.trim());
      setBusy(null);
    }
  };
  const onKeyDown = (e: KeyboardEvent) => {
    if (e.key !== 'Escape' || e.nativeEvent.isComposing) return;
    e.preventDefault();
    e.stopPropagation();
    if (draftChanged(draft)) cancel.current?.focus(); else cancelIt();
  };

  return (
    <form ref={form} className="ny-edit" onSubmit={(e) => { void save(e); }} onKeyDown={onKeyDown} data-testid="todo-edit">
      <Field label={t('ui.NeedsPage.title')}>
        <textarea ref={title} rows={2} maxLength={500} value={now.title} onChange={(e) => set('title')(e.target.value)} data-testid="todo-edit-title" />
      </Field>
      <div className="ny-pair">
        <div role="group" aria-label={t('ui.NeedsPage.priority')}>
          <span>{t('ui.NeedsPage.priority')}</span>
          <div className="ny-pri">
            {PRIORITIES.map((p: Priority) => (
              <button key={p} type="button" aria-pressed={now.priority === p} className="bt-chip" data-testid={`todo-edit-pri-${p}`}
                onClick={() => set('priority')(p)}><i data-priority={p} aria-hidden />{t(`ui.NeedsPage.priority_${p}`)}</button>
            ))}
          </div>
        </div>
        <Field label={t('ui.NeedsPage.due')}>
          <input type="date" value={now.due} onChange={(e) => set('due')(e.target.value)} data-testid="todo-edit-due" />
        </Field>
      </div>
      <Field label={t('common.label.description')}>
        <textarea rows={5} maxLength={10000} value={now.description} placeholder={t('ui.NeedsPage.descriptionHint')} onChange={(e) => set('description')(e.target.value)} data-testid="todo-edit-desc" />
      </Field>
      <Field label={t('ui.NeedsPage.nextStep')}>
        <textarea rows={2} value={now.next} placeholder={t('ui.NeedsPage.nextStepHint')} onChange={(e) => set('next')(e.target.value)} data-testid="todo-edit-next" />
      </Field>
      {files.length > 0 && (
        <ul aria-label={t('ui.NeedsPage.attachments')}>
          {files.map((a) => (
            <li key={a.id} data-testid="todo-edit-file"><span>{a.filename}</span>
              <button type="button" className="icon-btn" onClick={() => { void remove(a); }} title={t('ui.NeedsPage.removeFile', { name: a.filename })}
                aria-label={t('ui.NeedsPage.removeFile', { name: a.filename })}><span className="material-symbols-outlined icon-sm" aria-hidden>close</span></button></li>
          ))}
        </ul>
      )}
      <input ref={pick} type="file" multiple hidden onChange={(e) => { void add(e.target.files); }} data-testid="todo-edit-pick" />
      <ErrorLine error={error} testid="todo-edit-error" />
      <Acts aside={<button type="button" className="btn-md btn-ghost" disabled={busy !== null} onClick={() => pick.current?.click()} data-testid="todo-edit-attach">{t('ui.NeedsPage.addFiles')}</button>}>
        <button type="submit" className="btn-md btn-primary" aria-disabled={busy !== null} data-testid="todo-edit-save">{busy === 'save' ? t('common.button.saving') : t('common.button.save')}</button>
        <button ref={cancel} type="button" className="btn-md btn-secondary" aria-disabled={busy === 'save'} onClick={cancelIt} data-testid="todo-edit-cancel">{t('common.button.cancel')}</button>
      </Acts>
    </form>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label><span>{label}</span>{children}</label>;
}
