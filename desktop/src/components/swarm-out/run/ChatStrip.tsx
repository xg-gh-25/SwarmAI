/**
 * The dispatch chat folded to a strip, while a file is beside a run's page: it says what the
 * chat does, because folded the person would not see that it waits for them, and unfolds it.
 * With a run's session open behind the file, that session has its own way back above it.
 *
 * @exports ChatStrip, CHAT_STRIP_WIDTH, StripState
 */
import { useTranslation } from 'react-i18next';

/** What it takes of the row (run.css .rp-strip). */
export const CHAT_STRIP_WIDTH = 38;
export type StripState = 'idle' | 'working' | 'waiting';

export function ChatStrip({ state, onOpen, onSession }: {
  state: StripState; onOpen: () => void;
  /** a run's session is open behind the file */
  onSession?: () => void;
}) {
  const { t } = useTranslation();
  const says = state === 'waiting' ? t('ui.CanvasBeside.waiting') : state === 'working' ? t('ui.CanvasBeside.working') : '';
  const name = t('swarmOut.runPage.dispatch');
  const item = (label: string, dot: StripState, title: string, onClick: () => void, testId: string) => (
    <button type="button" className="canvas-strip" data-state={dot} onClick={onClick} title={title} aria-label={title} data-testid={testId}>
      <span className="material-symbols-outlined icon-md" aria-hidden>chevron_left</span>
      <span className="canvas-strip-dot" aria-hidden />
      <span className="canvas-rail-text text-small" aria-live="polite">{label}</span>
    </button>
  );
  const show = t('ui.CanvasBeside.openLeft', { name });
  return (
    <div className="rp-strip" data-testid="run-chat-strips">
      {onSession && item(t('swarmOut.runPage.session'), 'idle', t('ui.CanvasBeside.openLeft', { name: t('swarmOut.runPage.session') }), onSession, 'run-session-strip')}
      {item(says ? `${name} · ${says}` : name, state, says ? `${show}. ${says}` : show, onOpen, 'run-chat-strip')}
    </div>
  );
}
