/**
 * The card of a turn that could not reach the model (backend session_utils
 * MODEL_BLOCKED_CODES): what is wrong and what to check, in the UI language, and what
 * happens next.
 *
 * - While the turn waits (stores/modelWaitStore, matched by the failed outcome's time):
 *   the conversation is saved and goes on by itself, with Try now and Stop waiting.
 * - Not waiting (stopped, given up, a turn that never waits): Continue, when given.
 * - Missing credentials: the existing Fix the sign-in button.
 * - The raw API error stays behind Details.
 *
 * Exports: `ModelBlockedCard`.
 */
import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { fixSignIn } from '../common/settingsEvents';
import { chatService } from '../../services/chat';
import { MODEL_BLOCKED_KIND, modelWaitStore, useModelWait, type ModelBlockedCode } from '../../stores/modelWaitStore';

export interface ModelBlockedCardProps {
  code: ModelBlockedCode;
  /** the raw API error */
  detail?: string;
  sessionId?: string;
  /** the failed turn_outcome's `at` */
  outcomeAt?: string;
  /** the Continue button's action; absent on an older turn's card */
  continueButton?: React.ReactNode;
  /** nothing to press: a read-only history, or the reply is already going on */
  inert?: boolean;
}

export function ModelBlockedCard({ code, detail, sessionId, outcomeAt, continueButton, inert }: ModelBlockedCardProps) {
  const { t } = useTranslation();
  const wait = useModelWait(sessionId);
  const waiting = !inert && !!wait && !!outcomeAt && wait.outcomeAt === outcomeAt;
  const [state, setState] = useState<'idle' | 'checking' | 'still' | 'failed'>('idle');
  const kind = MODEL_BLOCKED_KIND[code];
  const title = kind === 'region' ? t('chat.modelBlocked.regionTitle')
    : kind === 'credentials' ? t('chat.modelBlocked.credentialsTitle') : t('chat.modelBlocked.connectionTitle');
  const check = kind === 'region' ? t('chat.modelBlocked.regionCheck')
    : kind === 'credentials' ? t('chat.modelBlocked.credentialsCheck') : t('chat.modelBlocked.connectionCheck');

  const tryNow = async () => {
    setState('checking');
    try {
      const { waiting: stillWaits, reachable } = await chatService.tryModelWait(sessionId!);
      setState(stillWaits && reachable === false ? 'still' : 'idle');
    } catch { setState('failed'); }
  };
  const stop = async () => {
    try {
      await chatService.stopModelWait(sessionId!);
      modelWaitStore.apply(sessionId!, null);
    } catch { setState('failed'); }
  };

  return (
    <div role="status" data-testid="model-blocked-card"
      className="my-2 rounded-r-lg border-l-4 p-4"
      style={{ borderColor: 'var(--color-status-warning)', background: 'color-mix(in srgb, var(--color-status-warning) 8%, transparent)' }}>
      <div className="flex items-start gap-2">
        <span className="material-symbols-outlined icon-sm mt-0.5" style={{ color: 'var(--color-status-warning)' }} aria-hidden="true">cloud_off</span>
        <div className="min-w-0 flex-1">
          <p className="text-body font-semibold text-[var(--color-text)]">{title}</p>
          <p className="mt-1 text-body text-[var(--color-text-secondary)]">{check}</p>
          <p className="mt-1 text-body text-[var(--color-text-secondary)]" data-testid={waiting ? 'model-wait' : undefined}>
            {waiting ? t('chat.modelBlocked.waiting') : t('chat.modelBlocked.saved')}
          </p>
          {!inert && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              {kind === 'credentials' && (
                <button type="button" onClick={fixSignIn} data-testid="chat-error-fix-sign-in" className="btn-md btn-primary">
                  {t('credentialBanner.fixFromChat')}
                </button>
              )}
              {waiting ? (
                <>
                  <button type="button" onClick={tryNow} disabled={state === 'checking'} data-testid="model-wait-try"
                    className={`btn-md ${kind === 'credentials' ? 'btn-secondary' : 'btn-primary'}`}>
                    {state === 'checking' ? t('chat.modelBlocked.checking') : t('chat.modelBlocked.tryNow')}
                  </button>
                  <button type="button" onClick={stop} data-testid="model-wait-stop" className="btn-md btn-ghost">
                    {t('chat.modelBlocked.stopWaiting')}
                  </button>
                </>
              ) : continueButton}
              <span aria-live="polite" className="text-small text-[var(--color-text-muted)]">
                {waiting && state === 'still' ? t('chat.modelBlocked.stillBlocked')
                  : state === 'failed' ? t('chat.modelBlocked.actionFailed') : ''}
              </span>
            </div>
          )}
          {detail && (
            <details className="mt-3 text-small text-[var(--color-text-muted)]">
              <summary className="cursor-pointer">{t('chat.modelBlocked.details')}</summary>
              <p className="mt-1 break-words font-mono">{detail}</p>
            </details>
          )}
        </div>
      </div>
    </div>
  );
}
