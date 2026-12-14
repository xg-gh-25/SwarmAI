/**
 * NeedsYouDecisions — the person decides a Needs You item on its card (design
 * 2026-12-14-needs-you-direct-actions, its per-kind table). Before, a card could only send
 * a prompt to a chat, where an agent explained it and asked with a question card: three
 * steps for one yes/no, and a dead end in a chat that could not show the card.
 *
 * `decides(it)` says whether an item's kind is decided here (its context has what the
 * buttons need); `Decision` renders that kind's content and buttons, each calling its
 * source's own person-only route (services/needsYouActions.ts):
 *   - escalation: one button per option, SwarmAI's pick primary and marked;
 *   - governance: the rule, what it was checked against, up to three evidence lines;
 *     Approve / Reject / Later;
 *   - paused_run: a decision's options (then the run's own session continues it); a
 *     stopped or idle run: Resume / Drop (confirmed). Worktree and abandoned runs: chat;
 *   - ship_hold: Let it be pushed / Revert these commits (confirmed; reverting is code
 *     work, so the choice goes to chat with the item's prompt);
 *   - job_auth: Sign in, on Settings → Swarm AWS Account (a job runs the model through
 *     that account);
 *   - todo_stale: one row per ToDo, Keep (touched) / Cancel;
 *   - local_root: one row per repository, Keep / Remove (confirmed);
 *   - template_drift, brain_skill_copy, db_recovery: NeedsYouFileDecisions.tsx.
 * A staged context change is StagedChanges. Every other kind keeps the chat buttons.
 *
 * Every card keeps a secondary "Ask Swarm in chat" (fills the input with the item's
 * prompt). After an action the queue is read again; a refused call shows its reason. The
 * item's text (options, titles, rules) is untrusted: plain text only.
 *
 * @exports decides, Decision, DecisionProps
 */
import { useState, type ReactNode } from 'react';
import { useTranslation } from 'react-i18next';
import type { AttentionEntry } from '../../services/attention';
import { needsYouActions } from '../../services/needsYouActions';
import { openSettings } from '../common/settingsEvents';
import { MUTED, agoText } from './needYouParts';
import {
  AskSwarm, BTN_PRIMARY, BTN_SECONDARY, Buttons, Confirm, ErrorLine, ctxOf, list, promptOf, str, useAct,
} from './needsYouDecideParts';
import { DbRecoveryDecision, DriftDecision, SkillCopyDecision, fileDecides } from './NeedsYouFileDecisions';

export interface DecisionProps {
  it: AttentionEntry;
  /** Send a prompt to chat now (autoSend), and close the overlay once it landed. */
  onSend: (prompt: string) => void;
  /** Put a prompt in the chat input (the "Ask Swarm in chat" button). */
  onFill: (prompt: string) => void;
  /** Open a session in a chat tab with *prompt* in its input; whether it opened. */
  onContinue?: (sessionId: string, prompt: string) => Promise<boolean>;
  /** Close the overlay (after a session was opened). */
  onClose: () => void;
}

const RUN_STATES_DECIDED = new Set(['decision', 'stopped', 'idle']);

/** Whether the item is decided on its card (its kind, with the context its buttons need). */
export function decides(it: AttentionEntry): boolean {
  const c = ctxOf(it);
  switch (c.kind) {
    case 'escalation': return !!str(c.project) && !!str(c.escalation_id) && list(c.options).length > 0;
    case 'governance': return !!str(c.proposal_id);
    case 'paused_run':
      if (!str(c.run_id) || !RUN_STATES_DECIDED.has(str(c.state))) return false;
      return str(c.state) !== 'decision' || (!!str(c.request_id) && list(c.options).length > 0);
    case 'ship_hold': return !!str(c.repo) && !!str(c.landing);
    case 'job_auth': return !!str(c.settings_tab);
    case 'todo_stale': return list(c.todos).length > 0;
    case 'local_root': return !!str(c.brain) && Array.isArray(c.paths) && c.paths.length > 0;
    default: return fileDecides(it);
  }
}

export function Decision(props: DecisionProps) {
  const { it, onFill } = props;
  const ask = <AskSwarm onAsk={() => onFill(promptOf(it))} />;
  const kind = str(ctxOf(it).kind);
  const body: Record<string, () => ReactNode> = {
    escalation: () => <EscalationDecision {...props} ask={ask} />,
    governance: () => <GovernanceDecision {...props} ask={ask} />,
    paused_run: () => <RunDecision {...props} ask={ask} />,
    ship_hold: () => <ShipHoldDecision {...props} ask={ask} />,
    job_auth: () => <JobAuthDecision {...props} ask={ask} />,
    todo_stale: () => <StaleTodosDecision {...props} ask={ask} />,
    local_root: () => <LocalRootsDecision {...props} ask={ask} />,
    template_drift: () => <DriftDecision it={it} onSend={props.onSend} ask={ask} />,
    brain_skill_copy: () => <SkillCopyDecision it={it} ask={ask} />,
    db_recovery: () => <DbRecoveryDecision it={it} ask={ask} />,
  };
  return <div data-testid="needs-you-decision" data-kind={kind}>{body[kind]?.() ?? null}</div>;
}

type Part = DecisionProps & { ask: ReactNode };

function EscalationDecision({ it, ask }: Part) {
  const { t } = useTranslation();
  const c = ctxOf(it);
  const { busy, error, run } = useAct();
  const recommended = str(c.recommended);
  return (
    <>
      <Buttons ask={ask}>
        {list(c.options).map((o) => {
          const id = str(o.id);
          const pick = id === recommended;
          return (
            <button key={id} type="button" className={pick ? BTN_PRIMARY : BTN_SECONDARY} disabled={busy !== null}
              data-testid="needs-you-option" data-id={id}
              onClick={() => { void run(id, () => needsYouActions.answerEscalation(str(c.project), str(c.escalation_id), id)); }}>
              {str(o.label)}{pick ? t('needYou.decide.escalation.recommended') : ''}
            </button>
          );
        })}
      </Buttons>
      <ErrorLine error={error} />
    </>
  );
}

function GovernanceDecision({ it, ask }: Part) {
  const { t } = useTranslation();
  const c = ctxOf(it);
  const { busy, error, run } = useAct();
  const id = str(c.proposal_id);
  const rule = str(c.rule);
  const checked = str(c.checked);
  const evidence = (Array.isArray(c.evidence) ? c.evidence : []).filter((e): e is string => typeof e === 'string').slice(0, 3);
  const decide = (d: 'accept' | 'reject' | 'defer') => { void run(d, () => needsYouActions.decideGovernance(id, d)); };
  return (
    <>
      {(rule || checked || evidence.length > 0) && (
        <div className="mt-2 space-y-1 text-small" data-testid="needs-you-governance">
          {rule && <p className="text-[var(--color-text)]">{rule}</p>}
          {checked && <p className={MUTED}>{t('needYou.decide.governance.checked', { checked })}</p>}
          {evidence.length > 0 && (
            <ul className={`list-disc pl-4 ${MUTED}`}>{evidence.map((e, i) => <li key={i}>{e}</li>)}</ul>
          )}
        </div>
      )}
      <Buttons ask={ask}>
        <button type="button" className={BTN_PRIMARY} disabled={busy !== null} data-testid="needs-you-governance-accept"
          onClick={() => decide('accept')}>{t('needYou.decide.governance.accept')}</button>
        <button type="button" className={BTN_SECONDARY} disabled={busy !== null} data-testid="needs-you-governance-reject"
          onClick={() => decide('reject')}>{t('needYou.decide.governance.reject')}</button>
        <button type="button" className={BTN_SECONDARY} disabled={busy !== null} data-testid="needs-you-governance-defer"
          onClick={() => decide('defer')}>{t('needYou.decide.governance.defer')}</button>
      </Buttons>
      <ErrorLine error={error} />
    </>
  );
}

/** A run waiting on the person: its decision's options, or Resume / Drop. A run moves on
 *  only in its own session: after the answer or the resume, that session opens with the
 *  continue prompt in its input (as the Pipeline dashboard does); where it cannot open,
 *  the card says where to continue. */
function RunDecision({ it, ask, onContinue, onClose }: Part) {
  const { t } = useTranslation();
  const c = ctxOf(it);
  const { busy, error, run } = useAct();
  const [confirming, setConfirming] = useState(false);
  const [note, setNote] = useState('');
  const runId = str(c.run_id);
  const state = str(c.state);
  const goOn = async (sessionId: string | null, prompt: string) => {
    const sid = sessionId || str(c.owner_session_id);
    if (sid && onContinue && await onContinue(sid, prompt)) { onClose(); return; }
    setNote(t('needYou.decide.run.continueThere', { id: runId }));
  };
  const answer = (optionId: string, label: string) => {
    void run(`answer:${optionId}`, async () => {
      const { ownerSessionId } = await needsYouActions.answerRunDecision(runId, str(c.request_id), optionId);
      await goOn(ownerSessionId,
        `I answered decision ${str(c.request_id)} on Needs You: ${optionId} — ${label}. ${str(c.continue_prompt)}`);
    });
  };
  const resume = () => {
    void run('resume', async () => {
      if (state === 'idle') { await goOn(null, str(c.continue_prompt)); return; }  // active: only its session drives it
      const { ownerSessionId } = await needsYouActions.resumeRun(runId);
      await goOn(ownerSessionId, str(c.continue_prompt));
    });
  };
  const drop = () => { void run('cancel', () => needsYouActions.cancelRun(runId)).then(() => setConfirming(false)); };
  return (
    <>
      {state === 'decision' && str(c.question) && <p className="mt-2 text-body" data-testid="needs-you-run-question">{str(c.question)}</p>}
      <Buttons ask={ask}>
        {state === 'decision' ? list(c.options).map((o, i) => (
          <button key={str(o.id)} type="button" className={i === 0 ? BTN_PRIMARY : BTN_SECONDARY} disabled={busy !== null}
            data-testid="needs-you-option" data-id={str(o.id)} onClick={() => answer(str(o.id), str(o.label))}>
            {str(o.label)}
          </button>
        )) : (
          <>
            <button type="button" className={BTN_PRIMARY} disabled={busy !== null || confirming} data-testid="needs-you-run-resume"
              onClick={resume}>{t('needYou.decide.run.resume')}</button>
            <button type="button" className={BTN_SECONDARY} disabled={busy !== null || confirming} data-testid="needs-you-run-cancel"
              onClick={() => setConfirming(true)}>{t('needYou.decide.run.cancel')}</button>
          </>
        )}
      </Buttons>
      {confirming && (
        <Confirm testid="needs-you-run-cancel" what={t('needYou.decide.run.cancel')} consequence={t('needYou.decide.run.cancelConfirm')}
          busy={busy !== null} onConfirm={drop} onCancel={() => setConfirming(false)} />
      )}
      {note && <p className={`mt-1.5 text-small ${MUTED}`} role="status" data-testid="needs-you-run-note">{note}</p>}
      <ErrorLine error={error} />
    </>
  );
}

/** An owner's hold on a push: release it here; reverting is code work, so that choice is
 *  sent to chat with the item's prompt. */
function ShipHoldDecision({ it, ask, onSend }: Part) {
  const { t } = useTranslation();
  const c = ctxOf(it);
  const { busy, error, run } = useAct();
  const [confirming, setConfirming] = useState(false);
  return (
    <>
      <Buttons ask={ask}>
        <button type="button" className={BTN_PRIMARY} disabled={busy !== null || confirming} data-testid="needs-you-ship-release"
          onClick={() => { void run('release', () => needsYouActions.releaseHold(str(c.repo), str(c.landing))); }}>
          {t('needYou.decide.ship.release')}
        </button>
        <button type="button" className={BTN_SECONDARY} disabled={busy !== null || confirming} data-testid="needs-you-ship-revert"
          onClick={() => setConfirming(true)}>{t('needYou.decide.ship.revert')}</button>
      </Buttons>
      {confirming && (
        <Confirm testid="needs-you-ship-revert" what={t('needYou.decide.ship.revert')} consequence={t('needYou.decide.ship.revertConfirm')}
          busy={busy !== null} onCancel={() => setConfirming(false)}
          onConfirm={() => { setConfirming(false); onSend(`${promptOf(it)}\n\n${t('needYou.decide.ship.revertChoice')}`); }} />
      )}
      <ErrorLine error={error} />
    </>
  );
}

/** A job that cannot sign in: the sign-in is renewed on its Settings page (Settings is an
 *  overlay: it takes this one's place). */
function JobAuthDecision({ it, ask }: Part) {
  const { t } = useTranslation();
  const tab = str(ctxOf(it).settings_tab);
  return (
    <Buttons ask={ask}>
      <button type="button" className={BTN_PRIMARY} data-testid="needs-you-sign-in" title={t('needYou.decide.jobAuth.where')}
        onClick={() => openSettings(tab)}>{t('needYou.decide.jobAuth.signIn')}</button>
    </Buttons>
  );
}

/** One row per ToDo nobody touched for long: Keep (touched, no longer stale) / Cancel. */
function StaleTodosDecision({ it, ask }: Part) {
  const c = ctxOf(it);
  return (
    <>
      <ul className="mt-2 divide-y divide-[var(--color-border)]" data-testid="needs-you-todos">
        {list(c.todos).map((todo) => <StaleTodoRow key={str(todo.id)} todo={todo} />)}
      </ul>
      <Buttons ask={ask}>{null}</Buttons>
    </>
  );
}

function StaleTodoRow({ todo }: { todo: Record<string, unknown> }) {
  const { t } = useTranslation();
  const { busy, error, run } = useAct();
  const id = str(todo.id);
  const ago = agoText(t, str(todo.since) || null);
  return (
    <li className="py-1.5" data-testid="needs-you-todo" data-id={id}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="min-w-0 flex-1 truncate text-body" title={str(todo.title)}>{str(todo.title)}</span>
        {ago && <span className={`whitespace-nowrap text-small ${MUTED}`}>{t('needYou.decide.todo.untouched', { ago })}</span>}
        <button type="button" className={BTN_PRIMARY} disabled={busy !== null} data-testid="needs-you-todo-keep"
          onClick={() => { void run('keep', () => needsYouActions.keepTodo(id)); }}>{t('needYou.decide.todo.keep')}</button>
        <button type="button" className={BTN_SECONDARY} disabled={busy !== null} data-testid="needs-you-todo-cancel"
          onClick={() => { void run('cancel', () => needsYouActions.cancelTodo(id)); }}>{t('needYou.decide.todo.cancel')}</button>
      </div>
      <ErrorLine error={error} />
    </li>
  );
}

/** One row per repository a Brain started reading: Keep / Remove (confirmed). */
function LocalRootsDecision({ it, ask }: Part) {
  const c = ctxOf(it);
  const brain = str(c.brain);
  const paths = (Array.isArray(c.paths) ? c.paths : []).filter((p): p is string => typeof p === 'string' && !!p);
  return (
    <>
      <ul className="mt-2 divide-y divide-[var(--color-border)]" data-testid="needs-you-roots">
        {paths.map((p) => <LocalRootRow key={p} brain={brain} path={p} />)}
      </ul>
      <Buttons ask={ask}>{null}</Buttons>
    </>
  );
}

function LocalRootRow({ brain, path }: { brain: string; path: string }) {
  const { t } = useTranslation();
  const { busy, error, run } = useAct();
  const [confirming, setConfirming] = useState(false);
  const name = path.split(/[\\/]/).filter(Boolean).pop() || path;
  return (
    <li className="py-1.5" data-testid="needs-you-root" data-path={path}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="min-w-0 flex-1 truncate text-body" title={path}>
          <b className="font-semibold">{name}</b> <span className={`text-small ${MUTED}`}>{path}</span>
        </span>
        <button type="button" className={BTN_PRIMARY} disabled={busy !== null || confirming} data-testid="needs-you-root-keep"
          onClick={() => { void run('keep', () => needsYouActions.keepLocalRoot(brain, path)); }}>{t('needYou.decide.root.keep')}</button>
        <button type="button" className={BTN_SECONDARY} disabled={busy !== null || confirming} data-testid="needs-you-root-remove"
          onClick={() => setConfirming(true)}>{t('needYou.decide.root.remove')}</button>
      </div>
      {confirming && (
        <Confirm testid="needs-you-root-remove" what={t('needYou.decide.root.remove')} consequence={t('needYou.decide.root.removeConfirm', { name })}
          busy={busy !== null} onCancel={() => setConfirming(false)}
          onConfirm={() => { void run('remove', () => needsYouActions.removeLocalRoot(brain, path)).then(() => setConfirming(false)); }} />
      )}
      <ErrorLine error={error} />
    </li>
  );
}

