/**
 * What can be done with a run now (the pop-up's footer, the end of its page), exactly as the backend gave it (the run's
 * ``actions``, core/swarm_out_settle.derive), each command in its fixed place (design
 * docs/design/2026-12-27-hive-run-popup.md §4.4): discard apart on the left; on the right the
 * Hive session, stop, send back, and what accepts the run last.
 *
 * At most one button is solid, and only while the run waits on the person: their main command,
 * unless the question they have to answer is on the page (its own Submit is the solid one).
 *
 * A command that needs words or a confirmation opens in place, over the footer: never a
 * dialog. What was typed stays, per command, until it is sent. Single keys (A R S O W, Shift D)
 * give the commands; on the changes page only the ones it shows.
 *
 * @exports RunActions, PanelMode
 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { swarmOutService, type SwarmOutAction, type SwarmOutOwner, type SwarmOutRun } from '../../services/swarmOut';
import { modKeyLabel } from '../../utils/platform';
import { getOverlayCtxBridge } from '../layout/overlayRegistry';
import { useOpenRun } from './openSession';
import { Kbd, muted } from './popParts';
import { actionsOf, commandForKey, commandMeta, stageOf, typingIn, unsealedCommits } from './runReview';
import { detailOf, OK_TEXT, WARN_TEXT } from './runText';
import { keepDraft, sentDraft, type Drafts } from './runDrafts';
import { TONE_VAR } from './tone';
import type { Correction } from './useCorrection';
import type { TakeBack } from './useTakeBack';

/** what the footer shows: the commands, or one of them taking words or a confirmation */
export type PanelMode = 'list' | 'rerun' | 'discard' | 'manual' | 'keep' | 'revert';

/** The one solid button: the green that reads as text, its own text the page's ground (each
 *  readable on the other in both themes). */
const SOLID: React.CSSProperties = { background: OK_TEXT, color: 'var(--color-bg)', borderColor: 'transparent' };

/** A key belongs to the run when it is pressed inside its frame, or in a pop-up with focus
 *  nowhere. ``own``: only inside it (a page stands beside a chat: a letter typed with the focus
 *  nowhere is not a command). */
export function inScope(scope: React.RefObject<HTMLElement | null>, target: EventTarget | null, own = false): boolean {
  if (!(target instanceof Node) || target === document.body) return !own;
  return !!scope.current?.contains(target);
}

export function RunActions({ r, page = false, yours, cardAsks, hasCard, held, owner, correction, back, canLand, endedAt, review, mode, setMode, drafts,
  onReview, onBack, onFocusCard, onDone, onMerged, onLeave, scope }: {
  r: SwarmOutRun;
  /** at the end of the run's page: its session is opened from the page's head */
  page?: boolean;
  /** the run waits on the person (runReview.waitsOnPerson) */
  yours: boolean;
  /** an open question is on the page: its Submit is the solid button */
  cardAsks: boolean;
  /** some wait card is on the page */
  hasCard: boolean;
  /** an answer is half given in a card: nothing here leaves it */
  held: boolean;
  owner: SwarmOutOwner | null | undefined;
  correction: Correction; back: TakeBack;
  /** the run offers to merge its commits */
  canLand: boolean;
  /** the end of the result on screen, null while none is: an acceptance is of that one */
  endedAt: string | null;
  /** the changes page is shown */
  review: boolean;
  mode: PanelMode; setMode: (m: PanelMode) => void;
  /** what is typed and not sent, per box */
  drafts: Drafts;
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
      setMode('list');
      after();
    } catch (e) {
      if (alive.current) setError(t('swarmOut.review.failed', { error: detailOf(e, t('swarmOut.live.submitFailed')) }));
    } finally {
      if (alive.current) setInFlight(false);
    }
  }, [id, setMode, t, text]);

  const pick = (m: PanelMode) => { setError(null); setMode(m); };
  const give = (a: SwarmOutAction) => {
    if (busy) return;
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

  const failed = error && <div className="mb-2 break-words text-body" style={{ color: TONE_VAR.error }} role="alert" data-testid="swarm-out-review-error">{error}</div>;

  // ── a command taking words or a confirmation ──
  if (mode !== 'list') {
    const cancel = () => { setError(null); setMode('list'); };
    const send: Record<Exclude<PanelMode, 'list'>, () => void> = {
      rerun: () => { setMode('list'); correction.send(text, (here) => { sentDraft(id, 'rerun', text); if (here) onDone(false); }); },
      discard: () => { void run(() => swarmOutService.discard(id, text), () => onDone(true), 'discard'); },
      manual: () => { void run(() => swarmOutService.manualLanded(id), onMerged); },
      keep: () => { void run(() => swarmOutService.answerAsk(id, 'keep', text), () => onDone(true), 'keep'); },
      revert: () => { void run(() => swarmOutService.answerAsk(id, 'revert', text), () => onDone(false), 'revert'); },
    };
    const consequence = mode === 'discard' ? t(unsealedCommits(r) ? 'swarmOut.pop.box.discard.saysUnsealed' : 'swarmOut.pop.box.discard.says')
      : t(`swarmOut.pop.box.${mode}.says`);
    const danger = mode === 'discard' || mode === 'revert';
    return (
      <Foot page={page}>
        <Sheet mode={mode} id={id} danger={danger} solid={yours && !cardAsks && !danger} title={t(`swarmOut.pop.box.${mode}.title`)} consequence={consequence}
          confirm={t(`swarmOut.pop.box.${mode}.confirm`)} disabled={busy || (mode === 'rerun' && !text.trim())} failed={failed}
          text={mode === 'manual' ? null : text} onText={(v) => keepDraft(id, mode, v)} onCancel={cancel} onConfirm={send[mode]} />
      </Foot>
    );
  }

  const button = (a: SwarmOutAction, look: { solid?: boolean; label?: string } = {}) => {
    const m = commandMeta(a);
    const off = busy || (a.key === 'open_session' && (!openRun || held)) || (a.key === 'accept' && a.variant === 'verdict' && !endedAt);
    const cls = a.key === 'discard' ? 'btn-ghost' : a.key === 'stop' || a.key === 'revert' ? 'btn-danger' : look.solid ? 'btn-primary' : 'btn-secondary';
    return (
      <button key={a.key} type="button" disabled={off} onClick={() => give(a)} title={t(m.does)}
        className={`btn-lg ${cls} disabled:opacity-50`} style={look.solid ? SOLID : a.key === 'discard' ? { color: TONE_VAR.error, paddingLeft: 0 } : undefined}
        data-testid={`swarm-out-cmd-${a.key}`} data-primary={a.primary || undefined} data-variant={a.variant}>
        {look.label ?? t(m.name)}{m.hint && <Kbd>{m.hint}</Kbd>}
      </button>
    );
  };

  // ── the changes page ──
  if (review) {
    const n = back.left.length;
    const done = canLand && back.landable > 0 && n === 0;
    const says = done ? t('swarmOut.pop.land.all') : back.missed && n > 0 && !back.landing ? (back.landable > 1 ? t('swarmOut.pop.land.partly', { count: n }) : t('swarmOut.pop.land.notMerged'))
      : back.mergeable && owner?.busy ? t('swarmOut.pop.land.ownerBusy') : '';
    return (
      <Foot page={page}>
        {failed}
        <div className="flex flex-wrap items-center gap-2" data-testid="swarm-out-command-panel">
          <button type="button" className="btn-lg btn-secondary" onClick={onBack} data-testid="swarm-out-review-back">
            <span aria-hidden className="material-symbols-outlined icon-md">arrow_back</span>{t('swarmOut.pop.back')}<Kbd>Esc</Kbd></button>
          <span className={`min-w-0 flex-1 break-words text-body ${says ? 'order-first basis-full @min-[600px]:order-none @min-[600px]:basis-[200px] @min-[600px]:px-2.5' : ''}`} style={{ color: done ? OK_TEXT : WARN_TEXT }} role="status" data-testid="swarm-out-review-land-says">{says}</span>
          {rerun && button(rerun)}
          {back.mergeable && (
            <button type="button" className={`btn-lg ${yours && !cardAsks ? 'btn-primary' : 'btn-secondary'} disabled:opacity-50`} style={yours && !cardAsks ? SOLID : undefined}
              disabled={busy || !back.ready} onClick={back.land} data-testid="swarm-out-return-land">
              {t(back.landing ? 'swarmOut.pop.land.going' : 'swarmOut.pop.land.go')}<Kbd>A</Kbd></button>
          )}
        </div>
      </Foot>
    );
  }

  // ── the commands ──
  const accept = find('accept');
  const keep = find('keep');
  const discard = find('discard');
  const solid = (a: SwarmOutAction) => yours && !cardAsks && a.primary;
  const order = [page ? undefined : find('open_session'), find('stop'), rerun, find('revert')].filter((a): a is SwarmOutAction => !!a);
  const elsewhere = !!find('answer') && !hasCard;
  // a run that offers nothing, and says nothing here, has no footer to draw
  if (!actions.some((a) => a.variant !== 'hint' && !(page && a.key === 'open_session')) && !elsewhere && !failed) return null;
  return (
    <Foot page={page}>
      {failed}
      <div className="flex flex-wrap items-center gap-2" data-testid="swarm-out-command-panel">
        {discard && button(discard)}
        <span className={`min-w-0 flex-1 px-2.5 text-body ${muted} ${elsewhere || (find('stop') && stageOf(r) === 'running') ? 'basis-[200px]' : ''}`}>
          {elsewhere ? (
            <span className="inline-flex flex-wrap items-center gap-2" data-testid="swarm-out-review-answer-elsewhere">
              {t(page ? 'swarmOut.runPage.answerInSession' : 'swarmOut.pop.answerElsewhere')}
              {!page && showSwarmOut && <button type="button" className="btn-sm btn-secondary" onClick={() => { showSwarmOut(); onLeave(); }}>{t('swarmOut.review.openSwarmOut')}<Kbd>W</Kbd></button>}
            </span>
          ) : find('stop') && stageOf(r) === 'running' ? t('swarmOut.pop.stopNote') : null}
        </span>
        {order.map((a) => button(a, { solid: solid(a) }))}
        {keep && <button type="button" className="btn-lg btn-ghost" disabled={busy} onClick={() => pick('keep')} data-testid="swarm-out-cmd-keep-note">{t('swarmOut.pop.addNote')}</button>}
        {keep && button(keep, { solid: solid(keep) })}
        {/* merging is on the changes page; here only when the person is the one to do it */}
        {accept && (accept.variant !== 'land' || yours) && button(accept, { solid: solid(accept), label: accept.variant === 'land' ? t('swarmOut.pop.reviewAndMerge') : undefined })}
      </div>
    </Foot>
  );
}

function Foot({ page, children }: { page: boolean; children: React.ReactNode }) {
  return <div className={page ? 'rp-foot' : 'border-t border-[var(--color-border)] bg-[var(--color-bg-chrome)] px-6 py-3'} data-testid="swarm-out-review-foot">{children}</div>;
}

/** One command over the footer: what it is, the words it takes, what it does, and one row:
 *  Cancel (Esc), then the confirm (⌘↩). */
function Sheet({ mode, id, danger, solid, title, consequence, confirm, disabled, failed, text, onText, onCancel, onConfirm }: {
  mode: PanelMode; id: string; danger: boolean; solid: boolean; title: string; consequence: string; confirm: string; disabled: boolean;
  failed: React.ReactNode;
  /** null: it takes no words */
  text: string | null; onText: (v: string) => void; onCancel: () => void; onConfirm: () => void;
}) {
  const { t } = useTranslation();
  const box = useRef<HTMLTextAreaElement>(null);
  const go = useRef<HTMLButtonElement>(null);
  useEffect(() => { (box.current ?? go.current)?.focus(); }, []);
  const field = `swarm-out-box-${id}`;
  return (
    <div data-testid="confirm-sheet" data-for={`swarm-out-review-${mode}`}
      onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) { e.preventDefault(); if (!disabled) onConfirm(); } }}>
      <div data-testid={`swarm-out-review-${mode}`}>
        <label htmlFor={text === null ? undefined : field} className="block text-body font-semibold" style={{ color: danger ? TONE_VAR.error : 'var(--color-text)' }}>{title}</label>
        {text !== null && (
          <textarea id={field} ref={box} rows={mode === 'rerun' ? 6 : 4} maxLength={mode === 'rerun' ? 20000 : mode === 'discard' ? 2000 : 4000}
            className={`mt-1.5 w-full resize-y rounded-lg border border-[var(--color-border)] bg-[var(--color-bg)] px-3 py-2 text-body text-[var(--color-text)] placeholder-[var(--color-text-muted)] focus:border-primary focus:outline-none ${mode === 'rerun' ? 'min-h-[84px]' : 'h-[56px] min-h-[56px]'}`}
            value={text} onChange={(e) => onText(e.target.value)} placeholder={t(`swarmOut.pop.box.${mode}.placeholder`)} data-testid="swarm-out-review-box" />
        )}
        <div className="mt-2">{failed}</div>
        <div className="flex flex-wrap items-center gap-2">
          <span className={`min-w-0 flex-1 basis-[240px] break-words text-body ${muted}`}>{consequence}</span>
          <button type="button" className="btn-lg btn-secondary" onClick={onCancel} data-testid="swarm-out-review-cancel">{t('swarmOut.review.cancel')}<Kbd>Esc</Kbd></button>
          <button ref={go} type="button" className={`btn-lg ${danger ? 'btn-danger' : solid ? 'btn-primary' : 'btn-soft'} disabled:opacity-50`} style={solid ? SOLID : undefined}
            disabled={disabled} onClick={onConfirm} data-testid="swarm-out-review-submit">{confirm}<Kbd>{modKeyLabel()}↩</Kbd></button>
        </div>
      </div>
    </div>
  );
}
