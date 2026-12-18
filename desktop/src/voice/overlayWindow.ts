/**
 * The names the main window, the overlay window and the shell (src-tauri/src/voice.rs) share.
 *
 * @module voice/overlayWindow
 */

/** the overlay window's label (voice.rs OVERLAY_LABEL) */
export const OVERLAY_LABEL = 'voice-overlay';

/** shell → main: the talk key went down or up ({state: 'pressed' | 'released'}) */
export const PTT_EVENT = 'voice-ptt';
/** shell → every window: the stop shortcut was pressed (the shell already called the backend) */
export const STOP_PRESSED_EVENT = 'computer-stop-pressed';
/** main → overlay: the state to render (voice/overlayState) */
export const OVERLAY_STATE_EVENT = 'voice-overlay-state';
/** overlay → main: the overlay loaded and wants the current state */
export const OVERLAY_READY_EVENT = 'voice-overlay-ready';
/** overlay → main: Stop was clicked (the overlay called the backend through the shell) */
export const OVERLAY_STOP_EVENT = 'voice-overlay-stop';
/** overlay → main: the person closed the overlay */
export const OVERLAY_DISMISS_EVENT = 'voice-overlay-dismiss';

/** Whether this webview is the overlay window: read from the Tauri metadata the shell injects
 *  before any script runs (synchronous, and no Tauri import, so a browser never throws). */
export function isVoiceOverlayWindow(): boolean {
  const w = window as unknown as {
    __TAURI_INTERNALS__?: { metadata?: { currentWindow?: { label?: string } } };
  };
  return w.__TAURI_INTERNALS__?.metadata?.currentWindow?.label === OVERLAY_LABEL;
}
