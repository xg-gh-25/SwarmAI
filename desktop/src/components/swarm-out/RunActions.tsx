/**
 * What can be done with a run now, in the foot of its one card (./RunStateBar), the same on its
 * page and in its pop-up; exactly as the backend gave it (the run's ``actions``,
 * core/swarm_out_settle.derive). In this order: the person's main command first, the way to the
 * session that has the run, what accepts or keeps it, its Hive session, send back, revert, stop,
 * and what cannot be undone last.
 *
 * At most one button is the main one, and only while the run waits on the person: their main
 * command, unless the question they have to answer is on the card (its own Submit is it then).
 *
 * A command that needs words or a confirmation opens in place of the commands: never a
 * dialog. What was typed stays, per command, until it is sent. Single keys (A R S O W, Shift D;
 * each on its button) give the commands; over the changes only the ones shown there.
 *
 * @exports RunActions, PanelMode
 */
import { Fragment, useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { swarmOutService, type SwarmOutAction, type SwarmOutOwner, type SwarmOutRun } from '../../services/swarmOut';
import { modKeyLabel } from '../../utils/platform';
import { getOverlayCtxBridge } from '../layout/overlayRegistry';
import { Act, Go } from '../look';
import { useOpenRun } from './openSession';
import { Kbd } from './popParts';
import { actionsOf, commandForKey, commandMeta, stageOf, typingIn, unsealedCommits } from './runReview';
import { detailOf } from './runText';
import { keepDraft, sentDraft, type Drafts } from './runDrafts';
import { isWholeAsk } from './run/useWholeRun';
import type { Correction } from './useCorrection';
import type { TakeBack } from './useTakeBack';

/** what the card's foot shows: the commands, or one of them taking words or a confirmation */
export type PanelMode = 'list' | 'rerun' | 'discard' | 'manual' | 'keep' | 'revert';

const ICON: Record<SwarmOutAction['key'], string> = {
  accept: 'check', keep: 'check', rerun: 'undo', revert: 'history', stop: 'stop_circle', open_session: 'forum', discard: 'delete', answer: 'help',
};
/** What cannot be undone from here. */
const DANGER: readonly SwarmOutAction['key'][] = ['discard', 'revert'];

/** A key belongs to the run when it is pressed inside its frame, or in a pop-up with focus
 *  nowhere. ``own``: only inside it (a page stands beside a chat: a letter typed with the focus
 *  nowhere is not a command). */
export function inScope(scope: React.RefObject<HTMLElement | null>, target: EventTarget | null, own = false): boolean {
  if (!(target instanceof Node) || target === document.body) return !own;
  return !!scope.current?.contains(target);
}

export function RunActions({ r, page = false, yours, cardAsks, hasCard, held, owner, correction, back, canLand, endedAt, review, mode, setMode, drafts,
  lead, onReview, onBack, onFocusCard, onDone, onMerged, onLeave, scope }: {
  r: SwarmOutRun;
  /** on the run's page: its session is opened from the page's head */
  page?: boolean;
  /** the run waits on the person (runReview.waitsOnPerson) */
  yours: boolean;
  /** an open question is on the card: its Submit is the main button */
  cardAsks: boolean;
  /** some question is on the card */
  hasCard: boolean;
  /** an answer is half given in a card: nothing here leaves it */
  held: boolean;
  owner: SwarmOutOwner | null | undefined;
  correction: Correction; back: TakeBack;
  /** the run offers to merge its commits */
  canLand: boolean;
  /** the end of the result on screen, null while none is: an acceptance is of that one */
  endedAt: string | null;
  /** the changes are shown */
  review: boolean;
  mode: PanelMode;
  /** ``sent``: the box is left because its words went out */
  setMode: (m: PanelMode, sent?: boolean) => void;
  /** what is typed and not sent, per box */
  drafts: Drafts;
  /** the way to the session that has the run */
  lead?: React.ReactNode;
  onReview: () => void; onBack: () => void; onFocusCard: () => void;
  /** a command went through; ``closed``: the run is settled now (move on) */
  onDone: (closed: boolean) => void;
  /** merged by hand: like any merge, the pop-up stays on the run */
  onMerged: () => void;
  onLeave: () => void;
  scope: React.RefObject<HTMLElement | null>;
}) {
  const { t } = useTranslation();
  const id = r.dispatch_id;
  const actions = actionsOf(r);
  const openRun = useOpenRun(r);
  const [inFlight, setInFlight] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const alive = useRef(true);
  useEffect(() => { alive.current = true; return () => { alive.current = false; }; }, []);
  // one command at a time: a second click or key is a separate event, after this is set
  const busy = inFlight || correction.sending || back.landing;
  const text = drafts[mode] ?? '';
  const showSwarmOut = getOverlayCtxBridge().showSwarmOut;

  const run = useCallback(async (fn: () => Promise<unknown>, after: () => void, of?: PanelMode) => {
    setInFlight(true); setError(null);
    try {
      await fn();
      if (of) sentDraft(id, of, text);
      if (!alive.current) return;
      setMode('list', true);
      after();
    } catch (e) {
      if (alive.current) setError(t('swarmOut.review.failed', { error: detailOf(e, t('swarmOut.live.submitFailed')) }));
    } finally {
      if (alive.current) setInFlight(false);
    }
  }, [id, setMode, t, text]);

  const pick = (m: PanelMode) => { setError(null); setMode(m); };
  // keep or revert: only once what is to decide was read (run/useWholeRun)
  const unread = (a: SwarmOutAction) => (a.key === 'keep' || a.key === 'revert') && r.funnel?.ask?.state === 'open' && !isWholeAsk(r.funnel.ask);
  const give = (a: SwarmOutAction) => {
    if (busy || unread(a)) return;
    switch (a.key) {
      case 'accept':
        if (a.variant === 'land') onReview();
        else if (a.variant === 'manual') pick('manual');
        else if (endedAt) { const at = endedAt; void run(() => swarmOutService.accept(id, at), () => onDone(true)); }
        return;
      // one click sends no note: one typed and not sent is not on screen
      case 'keep': void run(() => swarmOutService.answerAsk(id, 'keep', ''), () => onDone(true)); return;
      case 'rerun': case 'discard': case 'revert': pick(a.key); return;
      case 'stop': void run(() => swarmOutService.stop(id), () => onDone(false)); return;
      case 'open_session': if (openRun && !held) { onLeave(); openRun(); } return;
      case 'answer': if (hasCard) onFocusCard(); else if (page) openRun?.(); else if (showSwarmOut) { showSwarmOut(); onLeave(); } return;
      default:
    }
  };

  const find = (key: SwarmOutAction['key']) => actions.find((a) => a.key === key);
  const rerun = find('rerun');
  const onKeyRef = useRef<(e: KeyboardEvent) => void>(() => {});
  onKeyRef.current = (e) => {
    if (e.repeat || mode !== 'list' || typingIn(e.target) || !inScope(scope, e.target, page)) return;
    const a = commandForKey(actions, e);
    if (!a) return;
    if (review && a.key !== 'rerun' && !(a.key === 'accept' && a.variant === 'land')) return;
    e.preventDefault();
    if (review && a.key === 'accept') { if (back.mergeable && back.ready && !busy) back.land(); return; }
    give(a);
  };
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => onKeyRef.current(e);
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  // a key gives a command wherever the run is read: why it did not go through comes into view
  const errorRef = useRef<HTMLParagraphElement>(null);
  useEffect(() => { if (error) errorRef.current?.scrollIntoView?.({ block: 'nearest' }); }, [error]);
  const failed = error && <p ref={errorRef} className="rp-failed" role="alert" data-testid="swarm-out-review-error">{error}</p>;

  // ── a command taking words or a confirmation ──
  if (mode !== 'list') {
    const cancel = () => { setError(null); setMode('list'); };
    const send: Record<Exclude<PanelMode, 'list'>, () => void> = {
      rerun: () => { setMode('list', true); correction.send(text, (here) => { sentDraft(id, 'rerun', text); if (here) onDone(false); }); },
      discard: () => { void run(() => swarmOutService.discard(id, text), () => onDone(true), 'discard'); },
      manual: () => { void run(() => swarmOutService.manualLanded(id), onMerged); },
      keep: () => { void run(() => swarmOutService.answerAsk(id, 'keep', text), () => onDone(true), 'keep'); },
      revert: () => { void run(() => swarmOutService.answerAsk(id, 'revert', text), () => onDone(false), 'revert'); },
    };
    const consequence = mode === 'discard' ? t(unsealedCommits(r) ? 'swarmOut.pop.box.discard.saysUnsealed' : 'swarmOut.pop.box.discard.says')
      : t(`swarmOut.pop.box.${mode}.says`);
    const danger = mode === 'discard' || mode === 'revert';
    return (
      <Foot>
        <Sheet mode={mode} id={id} danger={danger} main={yours && !cardAsks && !danger} title={t(`swarmOut.pop.box.${mode}.title`)} consequence={consequence}
          confirm={t(`swarmOut.pop.box.${mode}.confirm`)} disabled={busy || (mode === 'rerun' && !text.trim())} failed={failed}
          text={mode === 'manual' ? null : text} onText={(v) => keepDraft(id, mode, v)} onCancel={cancel} onConfirm={send[mode]} aside={page && lead} />
      </Foot>
    );
  }

  const button = (a: SwarmOutAction, look: { main?: boolean; label?: string } = {}) => {
    const m = commandMeta(a);
    const off = busy || unread(a) || (a.key === 'open_session' && (!openRun || held)) || (a.key === 'accept' && a.variant === 'verdict' && !endedAt);
    return (
      <Act key={a.key} icon={a.key === 'accept' && a.variant === 'land' ? 'rate_review' : ICON[a.key]} main={look.main} danger={DANGER.includes(a.key)} disabled={off} onClick={() => give(a)}
        title={t(m.does)} data-testid={`swarm-out-cmd-${a.key}`} data-primary={a.primary || undefined} data-variant={a.variant}>{look.label ?? t(m.name)}{m.hint && <Kbd>{m.hint}</Kbd>}</Act>
    );
  };

  // ── over the changes ──
  if (review) {
    const n = back.left.length;
    const done = canLand && back.landable > 0 && n === 0;
    const says = done ? t('swarmOut.pop.land.all') : back.missed && n > 0 && !back.landing ? (back.landable > 1 ? t('swarmOut.pop.land.partly', { count: n }) : t('swarmOut.pop.land.notMerged'))
      : back.mergeable && owner?.busy ? t('swarmOut.pop.land.ownerBusy') : '';
    return (
      <Foot>
        {failed}
        <p className={says ? 'rp-says-now' : 'sr-only'} data-tone={done ? 'ok' : 'warn'} role="status" data-testid="swarm-out-review-land-says">{says}</p>
        <div className="lk-acts" data-testid="swarm-out-command-panel">
          <Act icon="arrow_back" onClick={onBack} data-testid="swarm-out-review-back">{t('swarmOut.pop.back')}<Kbd>Esc</Kbd></Act>
          {back.mergeable && (
            <Act icon="merge" main={yours && !cardAsks} disabled={busy || !back.ready} onClick={back.land} data-testid="swarm-out-return-land">
              {t(back.landing ? 'swarmOut.pop.land.going' : 'swarmOut.pop.land.go')}<Kbd>A</Kbd></Act>
          )}
          {rerun && button(rerun)}
          {lead}
        </div>
      </Foot>
    );
  }

  // ── the commands ──
  const accept = find('accept');
  const keep = find('keep');
  // merging is over the changes; offered here only when the person is the one to do it
  const accepts = accept && (accept.variant !== 'land' || yours) ? accept : undefined;
  const offered = [accepts, keep, page ? undefined : find('open_session'), rerun, find('revert'), find('stop'), find('discard')].filter((a): a is SwarmOutAction => !!a);
  const main = yours && !cardAsks ? offered.find((a) => a.primary) : undefined;
  const elsewhere = !!find('answer') && !hasCard;
  // a run that offers nothing, and says nothing here, has no foot to draw
  if (!offered.length && !lead && !elsewhere && !failed) return null;
  const drawn = (a: SwarmOutAction) => button(a, { main: a === main, label: a.key === 'accept' && a.variant === 'land' ? t('swarmOut.pop.reviewAndMerge') : undefined });
  return (
    <Foot>
      {failed}
      {elsewhere && (
        <p className="rp-says-now" data-testid="swarm-out-review-answer-elsewhere">
          {t(page ? 'swarmOut.runPage.answerInSession' : 'swarmOut.pop.answerElsewhere')}
          {!page && showSwarmOut && <Go onClick={() => { showSwarmOut(); onLeave(); }}>{t('swarmOut.review.openSwarmOut')}<Kbd>W</Kbd></Go>}
        </p>
      )}
      <div className="lk-acts" data-testid="swarm-out-command-panel">
        {main && drawn(main)}
        {lead}
        {offered.map((a) => (
          <Fragment key={a.key}>
            {a !== main && drawn(a)}
            {a.key === 'keep' && <Act icon="edit_note" disabled={busy} onClick={() => pick('keep')} data-testid="swarm-out-cmd-keep-note">{t('swarmOut.pop.addNote')}</Act>}
          </Fragment>
        ))}
      </div>
      {!elsewhere && find('stop') && stageOf(r) === 'running' && <p className="rp-note">{t('swarmOut.pop.stopNote')}</p>}
    </Foot>
  );
}

function Foot({ children }: { children: React.ReactNode }) {
  return <div className="lk-foot" data-testid="swarm-out-review-foot">{children}</div>;
}

/** One command in place of the others: what it is, the words it takes, what it does, and one
 *  row: the confirm (⌘↩), then Cancel (Esc). */
function Sheet({ mode, id, danger, main, title, consequence, confirm, disabled, failed, text, onText, onCancel, onConfirm, aside }: {
  mode: PanelMode; id: string; danger: boolean; main: boolean; title: string; consequence: string; confirm: string; disabled: boolean;
  failed: React.ReactNode;
  /** null: it takes no words */
  text: string | null; onText: (v: string) => void; onCancel: () => void; onConfirm: () => void;
  /** what stays within reach while the box is open */
  aside?: React.ReactNode;
}) {
  const { t } = useTranslation();
  const box = useRef<HTMLTextAreaElement>(null);
  const go = useRef<HTMLButtonElement>(null);
  useEffect(() => { (box.current ?? go.current)?.focus(); }, []);
  const field = `swarm-out-box-${id}`;
  return (
    <div data-testid="confirm-sheet" data-for={`swarm-out-review-${mode}`}
      onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); if (!disabled) onConfirm(); } }}>
      <div className="rp-sheet" data-danger={danger || undefined} data-testid={`swarm-out-review-${mode}`}>
        <label htmlFor={text === null ? undefined : field}>{title}</label>
        {text !== null && (
          <textarea id={field} ref={box} rows={mode === 'rerun' ? 6 : 4} maxLength={mode === 'rerun' ? 20000 : mode === 'discard' ? 2000 : 4000}
            value={text} onChange={(e) => onText(e.target.value)} placeholder={t(`swarmOut.pop.box.${mode}.placeholder`)} data-testid="swarm-out-review-box" />
        )}
        <p className="rp-note">{consequence}</p>
        {failed}
        <div className="lk-acts">
          <Act ref={go} icon={mode === 'rerun' ? 'send' : mode === 'discard' || mode === 'revert' ? ICON[mode] : 'check'} danger={danger} main={main} disabled={disabled} onClick={onConfirm} data-testid="swarm-out-review-submit">
            {confirm}<Kbd>{modKeyLabel()}↩</Kbd></Act>
          <Act onClick={onCancel} data-testid="swarm-out-review-cancel">{t('swarmOut.review.cancel')}<Kbd>Esc</Kbd></Act>
          {aside}
        </div>
      </div>
    </div>
  );
}
