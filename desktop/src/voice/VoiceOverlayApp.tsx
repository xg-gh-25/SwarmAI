/**
 * The voice overlay window's whole page (design docs/design/2026-12-18-computer-use.md §3.5):
 * a small pill on a transparent window showing what the voice entry is doing — listening,
 * the recognised text, "operating <app>", the result — with Stop while an app is operated.
 *
 * It holds no logic: the main window sends the state (voice/overlayState) and this renders
 * `describe(state)`. Stop asks the shell to call the backend (`computer_stop`, the same call
 * the stop shortcut makes) and tells the main window; × tells the main window to dismiss.
 * The window never takes focus (src-tauri voice.rs), so clicking here leaves the person's app
 * in front.
 *
 * @module voice/VoiceOverlayApp
 */
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { invoke } from '@tauri-apps/api/core';
import { emitTo, listen } from '@tauri-apps/api/event';
import { describe, INITIAL_OVERLAY_STATE, type VoiceOverlayState } from './overlayState';
import {
  OVERLAY_DISMISS_EVENT,
  OVERLAY_READY_EVENT,
  OVERLAY_STATE_EVENT,
  OVERLAY_STOP_EVENT,
  STOP_PRESSED_EVENT,
} from './overlayWindow';

const ICONS: Record<string, string> = {
  'voice.overlay.listening': 'mic',
  'voice.overlay.transcribing': 'graphic_eq',
  'voice.overlay.heard': 'hearing',
  'voice.overlay.operating': 'touch_app',
  'voice.overlay.operatingUnknown': 'touch_app',
  'voice.overlay.stopping': 'hourglass_top',
  'voice.overlay.done': 'check_circle',
  'voice.overlay.failed': 'error',
  'voice.overlay.idle': 'mic_none',
};

export default function VoiceOverlayApp() {
  const { t, i18n } = useTranslation();
  const [state, setState] = useState<VoiceOverlayState>(INITIAL_OVERLAY_STATE);
  const [stopFailed, setStopFailed] = useState(false);

  useEffect(() => {
    // a transparent page: the pill is the only thing drawn
    document.documentElement.style.background = 'transparent';
    document.body.style.background = 'transparent';
    const offs: Array<() => void> = [];
    let alive = true;
    void listen<VoiceOverlayState>(OVERLAY_STATE_EVENT, (e) => {
      setState(e.payload);
      if (!e.payload.lease) setStopFailed(false);
    }).then((off) => (alive ? offs.push(off) : off()));
    void listen<{ ok: boolean }>(STOP_PRESSED_EVENT, (e) => setStopFailed(!e.payload?.ok))
      .then((off) => (alive ? offs.push(off) : off()));
    void emitTo('main', OVERLAY_READY_EVENT, {});
    return () => {
      alive = false;
      offs.forEach((off) => off());
    };
  }, []);

  const view = describe(state);
  // it takes the place of what the person said: the window has room for one of them
  const stopKeyRefused = !stopFailed && view.showStop ? state.stopKeyRefused : null;
  const detail = view.detail && i18n.exists(view.detail) ? t(view.detail) : view.detail;

  const stop = () => {
    void emitTo('main', OVERLAY_STOP_EVENT, {});
    invoke('computer_stop').then(() => setStopFailed(false), () => setStopFailed(true));
  };

  return (
    <div className="h-screen w-screen p-2 select-none" data-testid="voice-overlay">
      <div className="h-full w-full rounded-2xl bg-[var(--color-card)]/95 border border-[var(--color-border)] shadow-lg px-4 py-3 flex items-center gap-3">
        <span className={`material-symbols-outlined icon-md ${state.phase === 'listening' ? 'text-red-500 animate-pulse' : 'text-[var(--color-primary)]'}`}>
          {ICONS[view.statusKey] ?? 'mic'}
        </span>
        <div className="flex-1 min-w-0">
          <p className="text-sm font-medium text-[var(--color-text)] truncate" data-testid="voice-overlay-status">
            {t(view.statusKey, view.statusValues)}
          </p>
          {detail && !stopKeyRefused && (
            <p className="text-xs text-[var(--color-text-muted)] line-clamp-2" data-testid="voice-overlay-detail">
              {detail}
            </p>
          )}
          {stopFailed && view.showStop && (
            <p className="text-xs text-[var(--color-error)]">{t('voice.overlay.stopFailed')}</p>
          )}
          {stopKeyRefused && (
            <p className="text-xs text-[var(--color-error)]" data-testid="voice-overlay-stop-key">
              {t('voice.overlay.stopKeyRefused', { key: stopKeyRefused })}
            </p>
          )}
        </div>
        {view.showStop ? (
          <button
            onClick={stop}
            disabled={view.stopping}
            className="btn-sm btn-danger disabled:opacity-50"
            data-testid="voice-overlay-stop"
          >
            {t('voice.overlay.stop')}
          </button>
        ) : (
          <button
            onClick={() => void emitTo('main', OVERLAY_DISMISS_EVENT, {})}
            aria-label={t('common.button.close')}
            className="text-[var(--color-text-muted)] hover:text-[var(--color-text)]"
          >
            <span className="material-symbols-outlined icon-sm">close</span>
          </button>
        )}
      </div>
    </div>
  );
}
