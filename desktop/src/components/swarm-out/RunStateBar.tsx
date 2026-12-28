/**
 * Who has a run now, in the one tinted card of its page and its pop-up (../look lk-focus): whose
 * turn it is as a tag, the state said once (./runState) and one quieter line; under them what the
 * run asks of the person (``children``), and in its foot every command that applies (``foot``,
 * ./RunActions). Its hue is whose turn it is: the person's, Swarm's, the Hive's, done; a run that
 * stopped and waits for the person reads as an error. While a correction is being sent back, the
 * second line is its progress, or why it was not sent.
 *
 * @exports RunStateBar, OwnerButton, canOpenOwner, turnHue
 */
/* eslint-disable react-refresh/only-export-components */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { chatService } from '../../services/chat';
import type { SwarmOutOwner } from '../../services/swarmOut';
import { getOverlayCtxBridge } from '../layout/overlayRegistry';
import { Act, Tag, type Hue } from '../look';
import type { PopRow, PopState, PopTone } from './runState';
import { statusOf, stepText } from './runText';
import type { Correction } from './useCorrection';

const HUE: Record<PopTone, Hue> = { you: 'soon', agent: 'judge', run: 'run', ok: 'good', off: 'off' };
/** Whose turn it is, in a word. A run nobody follows, one that does not move and one that cannot be
 *  read have none: whether anything is the person's is not known there, and the sentence says what is. */
const TURN: Record<PopRow, { word: 'you' | 'none' | 'run' | 'closed'; icon: string } | null> = {
  cleanup: { word: 'you', icon: 'schedule' }, keep: { word: 'you', icon: 'help' }, question: { word: 'you', icon: 'help' }, yours: { word: 'you', icon: 'front_hand' },
  ownerAsks: { word: 'you', icon: 'forum' }, stuck: null, owner: { word: 'none', icon: 'fact_check' }, unreachable: null,
  running: { word: 'run', icon: 'play_circle' }, done: { word: 'none', icon: 'check_circle' }, closed: { word: 'closed', icon: 'do_not_disturb_on' }, nobody: null,
};

const stoppedForYou = (state: PopState, stage: string) => stage === 'stopped' && state.tone === 'you';
/** The hue of whose turn it is. */
export const turnHue = (state: PopState, stage: string): Hue => (stoppedForYou(state, stage) ? 'error' : HUE[state.tone]);

export function RunStateBar({ state, stage, correction, kept, children, foot }: {
  state: PopState; stage: string; correction: Correction;
  /** the words of a correction are still in its box */
  kept: boolean;
  children?: React.ReactNode; foot?: React.ReactNode;
}) {
  const { t } = useTranslation();
  const failed = stoppedForYou(state, stage);
  const turn = TURN[state.row];
  return (
    <section className="lk-focus rp-now" data-hue={turnHue(state, stage)}
      data-testid="swarm-out-review-stage" data-stage={stage} data-row={state.row} data-tone={state.tone} data-live={state.live || undefined}>
      <div className="rp-now-head">
        {turn && <Tag icon={failed ? 'error' : turn.icon} data-testid="swarm-out-review-turn">{t(`swarmOut.pop.turn.${turn.word}`)}</Tag>}
        <h3><span role="status" data-testid="swarm-out-review-state">{state.title}</span></h3>
      </div>
      {correction.shown ? <SendingLine c={correction} kept={kept} /> : state.sub.length > 0 && (
        <p className="rp-now-sub" data-testid="swarm-out-review-sub">
          {state.sub.map((x, i) => (
            <span key={x.key}>{i > 0 && ' · '}<span data-testid={`swarm-out-review-${x.key}`}>{x.text}</span></span>
          ))}
        </p>
      )}
      {children}
      {foot}
    </section>
  );
}

/** A correction on its way: the step it is in now with the ones done before it, or why it was
 *  not sent. */
function SendingLine({ c, kept }: { c: Correction; kept: boolean }) {
  const { t } = useTranslation();
  const steps = c.view?.steps ?? [];
  return (
    <div className="rp-now-sub" role={c.error ? 'alert' : undefined} data-testid="swarm-out-review-sending" data-state={c.error ? 'failed' : 'sending'}>
      {c.error ? <>{t('swarmOut.pop.sending.failed', { error: c.error })}{kept && ` ${t('swarmOut.pop.sending.kept')}`}</> : (
        <>
          {t('swarmOut.pop.sending.title')} · <span data-testid="swarm-out-review-sending-now">{c.view?.now ? stepText(t, c.view.now) : t('swarmOut.pop.sending.starting')}</span>
          {steps.length > 0 && (
            <small>
              {steps.map((x, i) => (
                <span key={`${i}:${x.step}`} data-testid="swarm-out-review-sending-step">{i > 0 && ' · '}{stepText(t, x.step)}{typeof x.seconds === 'number' ? ` ${x.seconds.toFixed(1)} s` : ''}</span>
              ))}
            </small>
          )}
        </>
      )}
    </div>
  );
}

/** There is a way from here to the session that answers for the run. */
export function canOpenOwner(owner: SwarmOutOwner | null | undefined, sessionId: string | null): boolean {
  const bridge = getOverlayCtxBridge();
  return !!(owner?.hub ? bridge.showDispatchChat : sessionId && bridge.resumeSession);
}

/** Opens the session that answers for the run (``canOpenOwner``): the Swarm Out tab, or its own
 *  chat tab (the way History resumes one). One that is gone says so in its place, one that could
 *  not be opened now can be tried again. */
export function OwnerButton({ owner, sessionId, onLeave, held }: {
  owner: SwarmOutOwner | null | undefined; sessionId: string | null; onLeave: () => void;
  /** words or an answer half given: nothing here leaves them */
  held: boolean;
}) {
  const { t } = useTranslation();
  const [failed, setFailed] = useState<'gone' | 'notNow' | null>(null);
  const [busy, setBusy] = useState(false);
  const open = async () => {
    if (owner?.hub) { getOverlayCtxBridge().showDispatchChat?.(); onLeave(); return; }
    setBusy(true); setFailed(null);
    try {
      const session = await chatService.getSession(sessionId!);
      if (session && getOverlayCtxBridge().resumeSession?.(session)) onLeave(); else setFailed(session ? 'notNow' : 'gone');
    } catch (e) { setFailed(statusOf(e) === 404 ? 'gone' : 'notNow'); } finally { setBusy(false); }
  };
  const said = failed && <span role="status" className="rp-aside" data-testid="swarm-out-review-owner-failed">{t(`swarmOut.pop.ownerFailed.${failed}`)}</span>;
  return (
    <>
      {failed !== 'gone' && (
        <Act icon="chat" disabled={busy || held} onClick={() => { void open(); }} data-testid="swarm-out-review-owner">
          {t(owner?.hub ? 'swarmOut.pop.openHub' : 'swarmOut.pop.openOwner')}</Act>
      )}
      {said}
    </>
  );
}
