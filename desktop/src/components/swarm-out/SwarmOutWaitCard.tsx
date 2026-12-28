/**
 * SwarmOutWaitCard — one thing a Hive waits on the person for (a question, an approval,
 * a pipeline run's decision). It is asked with the chat's own parts (ActFrame / ActOption /
 * ActDone, design docs/design/2026-10-26-turn-cards-unified.md), so it works the same here as
 * in a chat tab (design docs/design/2026-10-31-swarm-out-single-loop-fixes.md §2.2), and has no
 * frame of its own (./waitCard.css): it stands in a card already, its options are rows and its
 * submit is at the left (../look).
 *
 * By the wait's phase (§2.1, from the backend):
 * - waiting: the card. A question is the chat's AskUserQuestion; a decision is one
 *   ActOption per option (pick, then "Submit choice", ⌘↩); an approval shows the command
 *   and Deny / Approve (no Approve for a command too long to show whole). Nothing is sent
 *   before the person submits.
 * - sent / taken / gone: one ActDone line with what was asked and what was chosen, then
 *   "waiting for the Hive", "Hive received", or "not used" (settled somewhere else). A
 *   submit turns the card into the sent line at once, not at the next poll.
 * - refused: the card, its choice kept but not sent again (an answer is written once),
 *   the reason by code, and "Open session" to answer on the Hive.
 * A failed submit shows the backend's reason under the card; the choice is kept.
 *
 * Everything a Hive wrote (question, options, command, reason) is shown as plain text.
 *
 * @exports SwarmOutWaitCard
 */
import './waitCard.css';
import { useCallback, useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import AskUserQuestion from '../common/AskUserQuestion';
import { ActDone, ActFrame, ActOption } from '../common/ActCard';
import { Act, Tag } from '../look';
import { swarmOutService, type SwarmOutAsk } from '../../services/swarmOut';
import { when } from './live';
import { modKeyLabel } from '../../utils/platform';

type Body = { answers?: Record<string, string>; decision?: 'approve' | 'deny'; option_id?: string };

function errText(e: unknown, fallback: string): string {
  const m = (e as { message?: string })?.message;
  return m && m.length < 300 ? m : fallback;
}

/** the classes the agent that answers for the run answers itself (backend core/approval_class) */
const HOST_CLASSES = new Set(['question', 'decision', 'hive_local', 'run_authorization']);

export function SwarmOutWaitCard({ wait, onAnswered, onDirty, onOpenSession, source, quiet = false, mine = false, held = false }: {
  wait: SwarmOutAsk;
  /** an answer was written: reload the runs */
  onAnswered: () => void;
  /** something is picked and not yet sent (a run card keeps it from a step away) */
  onDirty?: (dirty: boolean) => void;
  /** open the run's Hive session (refused: answer it there) */
  onOpenSession?: () => void;
  /** the line above the card naming where it comes from (the run view's own list) */
  source?: React.ReactNode;
  /** its submit is not the card's main button: the wait is not the person's now */
  quiet?: boolean;
  /** the run waits on the person: no session is said to answer it */
  mine?: boolean;
  /** an answer is half given here or in another card: the session does not open over it */
  held?: boolean;
}) {
  const { t } = useTranslation();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [pick, setPick] = useState<string | null>(null);
  const [sent, setSent] = useState<string | null>(null);   // what was just sent, until the next poll says
  // an older backend gives no phase: refused, else waiting
  const given = wait.phase ?? (wait.refused ? 'refused' : 'waiting');
  const phase = sent !== null && given === 'waiting' ? 'sent' : given;

  useEffect(() => { onDirty?.(pick !== null && phase === 'waiting'); }, [pick, phase, onDirty]);
  useEffect(() => () => onDirty?.(false), [onDirty]);

  const send = useCallback(async (body: Body, shown: string) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      await swarmOutService.answer(wait, body);
      setSent(shown);
      onAnswered();
    } catch (e) {
      setError(t('swarmOut.wait.failed', { error: errText(e, t('swarmOut.live.submitFailed')) }));
    } finally {
      setBusy(false);
    }
  }, [busy, onAnswered, t, wait]);

  const chosenText = (raw: string | undefined) => (wait.kind === 'approval'
    ? (raw === 'approve' ? t('swarmOut.wait.approved') : raw === 'deny' ? t('swarmOut.wait.denied') : (raw ?? ''))
    : (raw ?? ''));
  const asked = wait.question_text ?? (wait.kind === 'decision' ? wait.question
    : wait.kind === 'approval' ? wait.command : wait.questions?.[0]?.question) ?? '';
  const errorLine = error && (
    <p className="wc-note" data-tone="error" role="alert" data-testid="swarm-out-wait-error">{error}</p>
  );
  const wrap = (node: React.ReactNode) => (
    <div className="wc" data-testid="swarm-out-ask" data-phase={phase} data-kind={wait.kind}>
      {source && <p className="wc-note lk-cut" data-testid="swarm-out-ask-source-line">{source}</p>}
      {node}
      {errorLine}
    </div>
  );

  // ── answered: one line ────────────────────────────────────────────────────────
  if (phase === 'sent' || phase === 'taken' || phase === 'gone') {
    const chosen = phase === 'sent' && sent !== null ? sent : chosenText(wait.chosen);
    const tail = phase === 'sent' ? t('swarmOut.wait.sent')
      : phase === 'taken' ? t('swarmOut.wait.taken') : t('swarmOut.wait.gone');
    return wrap(
      <ActDone testId="swarm-out-wait-done" icon={phase === 'sent' ? 'schedule' : phase === 'taken' ? 'check' : 'remove'}
        label={wait.answered_by === 'host' ? t('swarmOut.wait.doneByAgent') : t('swarmOut.wait.done')}>
        <span className="whitespace-pre-wrap">{asked}</span> → <span className="text-[var(--color-text)]">{chosen}</span>{' '}
        <span data-testid="swarm-out-wait-phase" className={phase === 'sent' ? 'text-[var(--color-primary)]' : 'text-[var(--color-text-dim)]'}>· {tail}</span>
      </ActDone>,
    );
  }

  // ── refused: the card, the choice kept, the reason, and where to answer ─────────
  if (phase === 'refused') {
    const reason = t(`swarmOut.wait.reason.${wait.refused_reason ?? 'other'}`, { defaultValue: t('swarmOut.wait.reason.other') });
    return wrap(
      <ActFrame testId="swarm-out-wait-refused" icon="error" title={titleOf(wait, t)} meta={when(wait.asked_at)}
        footer={onOpenSession && (
          <Act icon="forum" disabled={held} onClick={onOpenSession} data-testid="swarm-out-wait-open">{t('swarmOut.wait.openSession')}</Act>
        )}>
        <div className="whitespace-pre-wrap">{asked}</div>
        {wait.chosen && <div className="text-[var(--color-text-secondary)]">→ {chosenText(wait.chosen)}</div>}
        <p className="wc-note" data-tone="error" data-testid="swarm-out-ask-refused">{t('swarmOut.wait.refused', { reason })}</p>
        <p className="wc-note">{t('swarmOut.wait.refusedHint')}</p>
      </ActFrame>,
    );
  }

  // ── waiting ─────────────────────────────────────────────────────────────────────
  // a wait the agent that answers for the run answers: it is handling it; the person may answer first
  const agentNote = !mine && HOST_CLASSES.has(wait.approval_class ?? '') && (
    <p className="wc-note" data-testid="swarm-out-wait-agent">{t('swarmOut.wait.agentAnswers')}</p>
  );
  const wrapWaiting = (node: React.ReactNode) => wrap(<>{agentNote}{node}</>);
  if (wait.kind === 'question') {
    const questions = (wait.questions ?? []).map((q) => ({
      question: q.question, header: q.header, multiSelect: q.multiSelect,
      options: q.options.map((o) => ({ label: o.label, description: o.description })),
    }));
    const omitted = (wait.omitted?.questions ?? 0) + (wait.omitted?.options ?? 0);
    return wrapWaiting(
      <>
        <AskUserQuestion questions={questions} toolUseId={wait.request_id} disabled={busy} onDirty={onDirty} quiet={quiet}
          onSubmit={(_id, answers) => { void send({ answers }, Object.values(answers).join(' · ')); }} />
        {omitted > 0 && (
          <p className="wc-note" data-testid="swarm-out-ask-omitted">{t('swarmOut.ask.omitted', { count: omitted })}</p>
        )}
      </>,
    );
  }

  if (wait.kind === 'approval') {
    return wrapWaiting(
      <ActFrame testId="swarm-out-wait-approval" icon="shield" title={titleOf(wait, t)}
        meta={`${t('swarmOut.wait.approvalMeta')} · ${when(wait.asked_at)}`}
        footer={(
          <>
            {!wait.truncated && <Act icon="check" main={!quiet} disabled={busy} onClick={() => { void send({ decision: 'approve' }, t('swarmOut.wait.approved')); }}>{t('swarmOut.ask.approve')}</Act>}
            {/* a key that leads to this card stands here: Enter must not approve by itself */}
            <Act icon="block" data-first-focus disabled={busy} onClick={() => { void send({ decision: 'deny' }, t('swarmOut.wait.denied')); }}>{t('swarmOut.ask.deny')}</Act>
          </>
        )}>
        {wait.tool_name && <p className="wc-note font-mono" data-testid="swarm-out-ask-tool">{wait.tool_name}</p>}
        {wait.reason && <p className="text-[var(--color-text-secondary)]">{wait.reason}</p>}
        <div className="wc-code"><code>{wait.command}</code></div>
        {wait.truncated && <p className="wc-note" data-tone="soon" data-testid="swarm-out-ask-truncated">{t('swarmOut.ask.truncated')}</p>}
      </ActFrame>,
    );
  }

  // a pipeline run's decision: pick one option, then submit
  const options = wait.options ?? [];
  const submit = () => {
    const o = options.find((x) => x.id === pick);
    if (!o || busy || wait.truncated) return;
    void send({ option_id: o.id }, `${o.id} — ${o.choice}`);
  };
  return wrapWaiting(
    <div onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); submit(); } }}>
      <ActFrame testId="swarm-out-wait-decision" icon="help" title={t('swarmOut.ask.decisionTitle')}
        meta={`${t('swarmOut.wait.decisionMeta')} · ${when(wait.asked_at)}`}
        footer={!wait.truncated && (
          <Act icon="send" main={!quiet} disabled={busy || pick === null} onClick={submit} data-testid="swarm-out-wait-submit">
            {t('swarmOut.wait.submit')}<span className="opacity-70 text-meta" aria-hidden>{modKeyLabel()}↩</span></Act>
        )}>
        <div className="whitespace-pre-wrap">{wait.question}</div>
        {wait.why && <p className="wc-note">{t('swarmOut.ask.decisionWhy', { why: wait.why })}</p>}
        {wait.truncated ? (
          <p className="wc-note" data-tone="soon" data-testid="swarm-out-ask-truncated">{t('swarmOut.ask.decisionTruncated')}</p>
        ) : (
          <div className="space-y-1.5" data-testid="swarm-out-ask-decision">
            {options.map((o) => (
              <ActOption key={o.id} selected={pick === o.id} disabled={busy} onClick={() => setPick(o.id)}
                label={`${o.id} — ${o.choice}`}
                description={(o.consequence || !o.reversible || o.risk === 'high') ? (
                  <>
                    {o.risk === 'high' && <><Tag hue="error">{t('swarmOut.ask.highRisk')}</Tag>{' '}</>}
                    {!o.reversible && <><Tag hue="soon">{t('swarmOut.ask.irreversible')}</Tag>{' '}</>}
                    {o.consequence}
                  </>
                ) : undefined} />
            ))}
          </div>
        )}
      </ActFrame>
    </div>,
  );
}

function titleOf(wait: SwarmOutAsk, t: (k: string) => string): string {
  return wait.kind === 'decision' ? t('swarmOut.ask.decisionTitle')
    : wait.kind === 'approval' ? t('swarmOut.ask.approvalTitle') : t('swarmOut.wait.questionMeta');
}
