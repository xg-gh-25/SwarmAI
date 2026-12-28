/**
 * A run's state, said once (./runState): a dot in its tone, one sentence, one
 * quieter line, and the way to the session that has the run. While a correction is being
 * sent back, the second line is its progress, or why it was not sent.
 *
 * @exports RunStateBar, OwnerButton
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { chatService } from '../../services/chat';
import type { SwarmOutOwner } from '../../services/swarmOut';
import { getOverlayCtxBridge } from '../layout/overlayRegistry';
import { POP_TONE, type PopState } from './runState';
import { statusOf, stepText } from './runText';
import type { Correction } from './useCorrection';
import { TONE_VAR } from './tone';

export function RunStateBar({ state, stage, correction, kept, children }: {
  state: PopState; stage: string; correction: Correction;
  /** the words of a correction are still in its box */
  kept: boolean;
  /** the button on the right */
  children?: React.ReactNode;
}) {
  const color = POP_TONE[state.tone];
  return (
    <div className="so-state-bar mx-6 grid grid-cols-[10px_minmax(0,1fr)] @min-[600px]:grid-cols-[10px_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-0.5 rounded-[10px] px-4 py-3"
      style={{ background: `color-mix(in srgb, ${color} 10%, transparent)` }}
      data-testid="swarm-out-review-stage" data-stage={stage} data-row={state.row} data-tone={state.tone} data-live={state.live || undefined}>
      <span aria-hidden className={`h-[9px] w-[9px] rounded-full ${state.live ? 'swarm-out-icon--busy' : ''}`} style={{ background: color }} />
      <div role="status" className="min-w-0 break-words text-heading font-semibold text-[var(--color-text)]" data-testid="swarm-out-review-state">{state.title}</div>
      {correction.shown ? <SendingLine c={correction} kept={kept} /> : state.sub.length > 0 && (
        <div className="col-start-2 min-w-0 break-words text-body text-[var(--color-text-secondary)]" data-testid="swarm-out-review-sub">
          {state.sub.map((x, i) => (
            <span key={x.key}>{i > 0 && ' · '}<span data-testid={`swarm-out-review-${x.key}`}>{x.text}</span></span>
          ))}
        </div>
      )}
      {children && <div className="col-start-2 mt-1.5 @min-[600px]:col-start-3 @min-[600px]:row-span-2 @min-[600px]:row-start-1 @min-[600px]:mt-0">{children}</div>}
    </div>
  );
}

/** A correction on its way: the step it is in now with the ones done before it on hover, or
 *  why it was not sent. */
function SendingLine({ c, kept }: { c: Correction; kept: boolean }) {
  const { t } = useTranslation();
  const steps = c.view?.steps ?? [];
  return (
    <div className="col-start-2 min-w-0 break-words text-body" role={c.error ? 'alert' : undefined}
      style={{ color: c.error ? TONE_VAR.error : 'var(--color-text-secondary)' }}
      data-testid="swarm-out-review-sending" data-state={c.error ? 'failed' : 'sending'}>
      {c.error ? <>{t('swarmOut.pop.sending.failed', { error: c.error })}{kept && ` ${t('swarmOut.pop.sending.kept')}`}</> : (
        <>
          {t('swarmOut.pop.sending.title')} · <span data-testid="swarm-out-review-sending-now">{c.view?.now ? stepText(t, c.view.now) : t('swarmOut.pop.sending.starting')}</span>
          {steps.length > 0 && (
            <span className="block text-small text-[var(--color-text-muted)]">
              {steps.map((x, i) => (
                <span key={`${i}:${x.step}`} data-testid="swarm-out-review-sending-step">{i > 0 && ' · '}{stepText(t, x.step)}{typeof x.seconds === 'number' ? ` ${x.seconds.toFixed(1)} s` : ''}</span>
              ))}
            </span>
          )}
        </>
      )}
    </div>
  );
}

/** Opens the session that answers for the run: the Swarm Out tab, or its own chat tab (the
 *  way History resumes one). Nothing when there is no way to open it from here; one that is
 *  gone says so in its place, one that could not be opened now can be tried again. */
export function OwnerButton({ owner, sessionId, onLeave, held }: {
  owner: SwarmOutOwner | null | undefined; sessionId: string | null; onLeave: () => void;
  /** words or an answer half given: nothing here leaves them */
  held: boolean;
}) {
  const { t } = useTranslation();
  const [failed, setFailed] = useState<'gone' | 'notNow' | null>(null);
  const [busy, setBusy] = useState(false);
  const bridge = getOverlayCtxBridge();
  if (!(owner?.hub ? bridge.showDispatchChat : sessionId && bridge.resumeSession)) return null;
  const open = async () => {
    if (owner?.hub) { bridge.showDispatchChat?.(); onLeave(); return; }
    setBusy(true); setFailed(null);
    try {
      const session = await chatService.getSession(sessionId!);
      if (session && getOverlayCtxBridge().resumeSession?.(session)) onLeave(); else setFailed(session ? 'notNow' : 'gone');
    } catch (e) { setFailed(statusOf(e) === 404 ? 'gone' : 'notNow'); } finally { setBusy(false); }
  };
  const said = failed && <span role="status" className="text-small text-[var(--color-text-secondary)]" data-testid="swarm-out-review-owner-failed">{t(`swarmOut.pop.ownerFailed.${failed}`)}</span>;
  if (failed === 'gone') return said;
  return (
    <span className="flex flex-wrap items-center gap-2">
      {said}
      <button type="button" className="btn-md btn-secondary" disabled={busy || held} onClick={() => { void open(); }} data-testid="swarm-out-review-owner">
        {t(owner?.hub ? 'swarmOut.pop.openHub' : 'swarmOut.pop.openOwner')}
      </button>
    </span>
  );
}
