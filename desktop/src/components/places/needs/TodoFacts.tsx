/**
 * TodoFacts — everything a ToDo says about itself, read-only: what it waits for or was closed
 * on, its next step, its description, its work packet, its files and its dates. The same in an
 * opened row and in a ToDo waiting for the person's confirmation. Its files are asked for when
 * it is shown, and open beside the page.
 */
import { useMemo, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQuery } from '@tanstack/react-query';
import type { ToDo, ToDoCondition } from '../../../types/todo';
import { fmtTs } from '../../layout/overlayShell';
import { parseWorkPacket } from '../../layout/todoWorkPacket';
import { usePageCanvas } from '../PageCanvas';
import { Act } from '../../look';
import { FileRow } from '../kit';
import { sizeText } from './FileDecisions';
import { useListed } from './parts';
import { attachmentsQuery } from './attachments';
import { dueDay, isDone, sourceLabel } from './todo';

type T = (key: string, opts?: Record<string, unknown>) => string;

/** Work it went out as in Swarm Out, one run or several. */
const isSwarmOut = (c: ToDoCondition) => c.kind === 'swarm_out_run' || c.kind === 'swarm_out_work';
const stateText = (t: T, s: string) => t(`ui.NeedsPage.state_${s}`, { defaultValue: s });

/** The fact it was closed on, in one sentence. */
function factText(t: T, c: ToDoCondition, observed: string): string {
  if (c.kind === 'date') return t('ui.NeedsPage.factDate', { at: c.at ?? '' });
  if (isSwarmOut(c)) return t('ui.NeedsPage.factRun', { state: stateText(t, observed) });
  return t('ui.NeedsPage.factOther', { kind: c.kind, ref: c.ref ?? '', observed });
}

/** What it waits for, in one sentence. */
function waitsText(t: T, c: ToDoCondition): string {
  if (c.kind === 'date') return t('ui.NeedsPage.waitsDate', { at: c.at ?? '' });
  const states = (c.states ?? []).join(' / ');
  if (isSwarmOut(c)) return t('ui.NeedsPage.waitsRun', { state: (c.states ?? []).map((s) => stateText(t, s)).join(' / ') });
  return t('ui.NeedsPage.waitsOther', { kind: c.kind, ref: c.ref ?? '', states });
}

function Fact({ label, children, testid }: { label: string; children: ReactNode; testid?: string }) {
  const { t } = useTranslation();
  return <div className="ny-fact" data-testid={testid}><dt>{label}{t('ui.Bots.colon')}</dt><dd>{children}</dd></div>;
}

/** `part`: which part of the page it is in (useListed). */
export function TodoFacts({ todo, part }: { todo: ToDo; part: string }) {
  const { t } = useTranslation();
  const { file, open } = usePageCanvas();
  const wp = parseWorkPacket(todo.linkedContext);
  const done = isDone(todo);
  const attached = useQuery(attachmentsQuery(todo.id));
  const files = useMemo(() => (attached.data ?? []).map((a) => ({ path: a.relPath, title: a.filename, size: a.size })), [attached.data]);
  useListed(part, files);
  const lists: Array<[string, string[] | undefined]> = [
    [t('ui.NeedsPage.files'), wp?.files], [t('ui.NeedsPage.designDocs'), wp?.design_docs], [t('ui.NeedsPage.commits'), wp?.commits],
    [t('ui.NeedsPage.sessions'), wp?.sessions], [t('ui.NeedsPage.memoryRefs'), wp?.memory_refs], [t('ui.NeedsPage.blockers'), wp?.blockers],
  ];
  const dates: Array<[string, string | null]> = [
    [t('ui.NeedsPage.created'), todo.createdAt], [t('ui.NeedsPage.handedOver'), todo.dispatchedAt],
    [t('ui.NeedsPage.completed'), todo.completedAt], [t('ui.NeedsPage.reviewed'), todo.reviewedAt],
  ];
  return (
    <dl className="ny-facts" data-testid="todo-facts">
      {done && todo.closedBy && (
        <Fact label={t(todo.closedBy.then === 'expire' ? 'ui.NeedsPage.lapsed' : 'ui.NeedsPage.closedBySwarm')} testid="todo-closedby">
          {factText(t, todo.closedBy.condition, todo.closedBy.observed)}
          {todo.closedBy.checkedAt && <small>{t('ui.NeedsPage.checkedAt', { when: fmtTs(todo.closedBy.checkedAt) })}</small>}
        </Fact>
      )}
      {done && todo.closedByJudge && (
        <Fact label={t('ui.NeedsPage.closedByCheck')} testid="todo-closedbyjudge">
          {t('ui.NeedsPage.closedByCheckNote')}
          <ul>{todo.closedByJudge.evidence.map((e) => <li key={e}><code>{e}</code></li>)}</ul>
          {todo.closedByJudge.at && <small>{t('ui.NeedsPage.checkedAt', { when: fmtTs(todo.closedByJudge.at) })}</small>}
        </Fact>
      )}
      {!done && todo.doneWhen && (
        <Fact label={t('ui.NeedsPage.waits')} testid="todo-waits">
          {waitsText(t, todo.doneWhen)}
          {todo.sourceType === 'manual' && <small>{t('ui.NeedsPage.waitsNote')}</small>}
        </Fact>
      )}
      {wp?.next_step && <Fact label={t('ui.NeedsPage.nextStep')} testid="todo-nextstep">{wp.next_step}</Fact>}
      {todo.description && <Fact label={t('common.label.description')}>{todo.description}</Fact>}
      {wp?.acceptance && <Fact label={t('ui.NeedsPage.doneWhen')}>{wp.acceptance}</Fact>}
      {lists.map(([label, items]) => items && items.length > 0 && (
        <Fact key={label} label={label}><ul>{items.map((x, i) => <li key={i}><code>{x}</code></li>)}</ul></Fact>
      ))}
      {wp?.notes && <Fact label={t('ui.NeedsPage.notes')}>{wp.notes}</Fact>}
      {files.length > 0 && (
        <Fact label={t('ui.NeedsPage.attachments')} testid="todo-attachments">
          {files.map((f) => <FileRow key={f.path} icon="attach_file" title={f.title} side={sizeText(f.size)} hint={f.title} open={file?.path === f.path}
            onOpen={() => open({ path: f.path, title: f.title })} testid="todo-attachment-open" />)}
        </Fact>
      )}
      {attached.isError && !attached.data && (
        <Fact label={t('ui.NeedsPage.attachments')}>{t('ui.NeedsPage.attachmentsUnread')}{' '}
          <Act small icon="refresh" onClick={() => { void attached.refetch(); }} data-testid="todo-attachments-retry">{t('common.button.retry')}</Act></Fact>
      )}
      <Fact label={t('ui.NeedsPage.dates')} testid="todo-dates">
        {[sourceLabel(t, todo.sourceType), todo.priority !== 'none' && `${t('ui.NeedsPage.priority')}: ${t(`ui.NeedsPage.priority_${todo.priority}`)}`,
          dueDay(todo) && `${t('ui.NeedsPage.due')}: ${dueDay(todo)}`, ...dates.filter(([, at]) => at).map(([label, at]) => `${label} ${fmtTs(at)}`)].filter(Boolean).join(' · ')}
      </Fact>
    </dl>
  );
}
