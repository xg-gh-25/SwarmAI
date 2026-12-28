/**
 * decisions — the ways to decide each kind of item the page decides itself, each a button of the
 * card's width calling its source's own person-only route (services/needsYouActions,
 * services/todos):
 * - an escalation: one per option, Swarm's pick filled
 * - a rule Swarm suggests: the rule, what it was checked against, up to three times it was
 *   needed; approve, reject, later
 * - a push an agent held back: let it go, or revert the commits. Reverting is code work: after
 *   a confirmation the choice goes to a chat with the item's prompt
 * - a ToDo said to be done: confirm, reopen; in the foot what the ToDo's row has: edit, delete
 * - a file: FileDecisions; a staged change: StagedChanges
 */
import { useContext, useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import { useQueryClient } from '@tanstack/react-query';
import type { AttentionEntry } from '../../../services/attention';
import type { ToDo } from '../../../types/todo';
import { needsYouActions } from '../../../services/needsYouActions';
import { todosService } from '../../../services/todos';
import { invalidateOverlay } from '../../layout/overlayQueries';
import { ctxOf, faceOf, list, promptOf, str } from './item';
import { HeadFocus, useAct } from './deciding';
import { todoDrafts, useTodoDraft } from './drafts';
import { DriftDecision, RecoveryDecision } from './FileDecisions';
import { StagedChanges } from './StagedChanges';
import { TodoEdit } from './TodoEdit';
import { TodoFacts } from './TodoFacts';
import { keepTodo } from './useTodos';
import { Act } from '../../look';
import { Choice, Choices, Confirm, ErrorLine, Foot } from './parts';

interface Props {
  it: AttentionEntry;
  /** the ToDo a confirmation is about, once the ToDos were read */
  todo?: ToDo;
  /** Send a prompt to a chat now. */
  onSend: (prompt: string) => void;
  /** what is not a decision: the file, the session of Swarm's try, asking first */
  aside: ReactNode;
}

export function Decision(props: Props) {
  switch (ctxOf(props.it).kind) {
    case 'context_staged': return <StagedChanges {...props} />;
    case 'escalation': return <Escalation {...props} />;
    case 'governance': return <Rule {...props} />;
    case 'ship_hold': return <HeldPush {...props} />;
    case 'todo_confirm': return <TodoDone {...props} />;
    case 'template_drift': return <DriftDecision {...props} />;
    case 'db_recovery': return <RecoveryDecision {...props} />;
    default: return null;
  }
}

function Escalation({ it, aside }: Props) {
  const { t } = useTranslation();
  const c = ctxOf(it);
  const { busy, error, run } = useAct(it);
  const picks = list(c.options);
  const recommended = str(c.recommended);
  return (
    <>
      <Choices>
        {picks.map((o) => {
          const id = str(o.id), label = str(o.label), best = id === recommended;
          return (
            <Choice key={id} pick={best} icon={best ? 'recommend' : 'check'} label={label} sub={best && t('ui.NeedsPage.swarmPick')} disabled={busy !== null} data-testid="needs-you-option" data-id={id}
              onClick={() => { void run(id, () => needsYouActions.answerEscalation(str(c.project), str(c.escalation_id), id), label); }} />
          );
        })}
      </Choices>
      <ErrorLine error={error} />
      <Foot say={t('ui.NeedsPage.oneDecides')}>{aside}</Foot>
    </>
  );
}

function Rule({ it, aside }: Props) {
  const { t } = useTranslation();
  const c = ctxOf(it);
  const { busy, error, run } = useAct(it);
  const rule = str(c.rule), checked = str(c.checked);
  const evidence = (Array.isArray(c.evidence) ? c.evidence : []).filter((e): e is string => typeof e === 'string').slice(0, 3);
  const verb = (d: 'accept' | 'reject' | 'defer', icon: string) => {
    const label = t(`needYou.decide.governance.${d}`);
    return <Choice pick={d === 'accept'} icon={icon} label={label} disabled={busy !== null} data-testid={`needs-you-governance-${d}`}
      onClick={() => { void run(d, () => needsYouActions.decideGovernance(str(c.proposal_id), d), label); }} />;
  };
  return (
    <>
      <div className="ny-rule" data-testid="needs-you-governance">
        {rule && rule !== faceOf(it).head && <p>{rule}</p>}
        {evidence.length > 0 && <><p><b>{t('ui.NeedsPage.evidence')}</b></p><ul>{evidence.map((e, i) => <li key={i}>{e}</li>)}</ul></>}
        {checked && <p className="bt-note">{t('needYou.decide.governance.checked', { checked })}</p>}
      </div>
      <Choices>{verb('accept', 'check')}{verb('reject', 'close')}{verb('defer', 'schedule')}</Choices>
      <ErrorLine error={error} />
      <Foot say={t('ui.NeedsPage.oneDecides')}>{aside}</Foot>
    </>
  );
}

function HeldPush({ it, aside, onSend }: Props) {
  const { t } = useTranslation();
  const c = ctxOf(it);
  const { busy, error, run } = useAct(it);
  const [asking, setAsking] = useState(false);
  const off = busy !== null || asking;
  const release = t('needYou.decide.ship.release'), revert = t('needYou.decide.ship.revert');
  return (
    <>
      <Choices>
        <Choice pick icon="publish" label={release} disabled={off} data-testid="needs-you-ship-release"
          onClick={() => { void run('release', () => needsYouActions.releaseHold(str(c.repo), str(c.landing)), release); }} />
        <Choice icon="undo" label={revert} disabled={off} data-testid="needs-you-ship-revert" onClick={() => setAsking(true)} />
      </Choices>
      {asking && (
        <Confirm testid="needs-you-ship-revert" what={revert} consequence={t('needYou.decide.ship.revertConfirm')} busy={busy !== null}
          onCancel={() => setAsking(false)}
          onConfirm={() => { setAsking(false); onSend(`${promptOf(it)}\n\n${t('needYou.decide.ship.revertChoice')}`); }} />
      )}
      <ErrorLine error={error} />
      <Foot>{aside}</Foot>
    </>
  );
}

function TodoDone({ it, aside, todo }: Props) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const id = str(ctxOf(it).todo_id);
  const { busy, error, run } = useAct(it);
  const toHead = useContext(HeadFocus);
  const editing = !!useTodoDraft(id);
  const [deleting, setDeleting] = useState(false);
  const off = busy !== null || deleting;
  const act = (key: string, call: () => Promise<ToDo | void>, said: string) => {
    void run(key, async () => { keepTodo(qc, id, (await call()) ?? null); void invalidateOverlay(qc, 'todo'); }, said);
  };
  const confirm = t(`ui.NeedsPage.confirm_${str(ctxOf(it).wait) || 'done'}`), reopen = t('ui.NeedsPage.reopen');
  if (editing && todo) return <TodoEdit todo={todo} onDone={toHead} />;
  return (
    <>
      {todo && <TodoFacts todo={todo} part="decide" />}
      <Choices>
        <Choice pick icon="check" label={confirm} disabled={off} onClick={() => act('confirm', () => todosService.confirm(id), confirm)} data-testid="needs-you-todo-confirm" />
        <Choice icon="undo" label={reopen} sub={t('ui.NeedsPage.reopenHint')} disabled={off} onClick={() => act('reopen', () => todosService.reopen(id), reopen)} data-testid="needs-you-todo-reopen" />
      </Choices>
      {deleting && <Confirm testid="needs-you-todo-delete" what={t('common.button.delete')} consequence={t('ui.NeedsPage.deleteConfirm')} busy={busy !== null}
        onCancel={() => setDeleting(false)} onConfirm={() => { act('delete', () => todosService.delete(id), t('common.button.delete')); setDeleting(false); }} />}
      <ErrorLine error={error} />
      <Foot>
        {todo && <Act small icon="edit" disabled={off} onClick={() => todoDrafts.start(todo)} data-testid="needs-you-todo-edit">{t('common.button.edit')}</Act>}
        <Act small icon="delete" disabled={off} onClick={() => setDeleting(true)} data-testid="needs-you-todo-delete">{t('common.button.delete')}</Act>
        {aside}
      </Foot>
    </>
  );
}
