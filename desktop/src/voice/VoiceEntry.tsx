/**
 * The voice entry in the main window (design docs/design/2026-12-18-computer-use.md §3.5).
 * Renders nothing: it wires the Tauri shell, the recorder, the session events hub and the
 * overlay window to the controller (voice/voiceEntryController), which holds the flow.
 *
 * Desktop only (it talks to the shell). The shortcuts come from the person's settings
 * (`voice_ptt_shortcut`, `voice_stop_shortcut`); Settings → General → Voice entry changes them
 * and sends `swarm:voice-shortcuts-changed`, which re-registers them here.
 *
 * @module voice/VoiceEntry
 */
import { useEffect, useRef } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { emitTo, listen } from '@tauri-apps/api/event';
import { useVoiceRecorder } from '../hooks/useVoiceRecorder';
import { sessionEvents } from '../services/sessionEvents';
import { settingsService } from '../services/settings';
import {
  createVoiceEntryController,
  DEFAULT_SHORTCUTS,
  type HubEnvelope,
  type VoiceEntryController,
  type VoiceShortcuts,
} from './voiceEntryController';
import {
  OVERLAY_DISMISS_EVENT,
  OVERLAY_LABEL,
  OVERLAY_READY_EVENT,
  OVERLAY_STATE_EVENT,
  OVERLAY_STOP_EVENT,
  PTT_EVENT,
  STOP_PRESSED_EVENT,
} from './overlayWindow';
import { getVoiceSessionId, recordVoiceSessionId, sendToVoiceSession } from './voiceSession';

/** Sent by Settings after it saved new shortcuts: `detail` = VoiceShortcuts; the listener
 *  answers through `detail.done(error | null)`. */
export const SHORTCUTS_CHANGED_EVENT = 'swarm:voice-shortcuts-changed';
export interface ShortcutsChangedDetail extends VoiceShortcuts {
  done?: (error: string | null) => void;
}

function shortcutsOf(cfg: Record<string, unknown>): VoiceShortcuts {
  const ptt = typeof cfg.voicePttShortcut === 'string' && cfg.voicePttShortcut ? cfg.voicePttShortcut : DEFAULT_SHORTCUTS.ptt;
  const stop = typeof cfg.voiceStopShortcut === 'string' && cfg.voiceStopShortcut ? cfg.voiceStopShortcut : DEFAULT_SHORTCUTS.stop;
  return { ptt, stop };
}

export default function VoiceEntry() {
  const controllerRef = useRef<VoiceEntryController | null>(null);

  const recorder = useVoiceRecorder({
    onTranscript: (text) => controllerRef.current?.onTranscript(text),
    onError: (message) => controllerRef.current?.onRecordingError(message),
    minDurationMs: 300,
  });
  const recorderRef = useRef(recorder);
  recorderRef.current = recorder;

  useEffect(() => {
    let alive = true;
    const offs: Array<() => void> = [];
    const keep = (p: Promise<() => void>) => p.then((off) => (alive ? offs.push(off) : off()));

    void (async () => {
      let shortcuts = DEFAULT_SHORTCUTS;
      try {
        shortcuts = shortcutsOf(await settingsService.getAPIConfiguration());
      } catch (e) {
        console.warn('[voice] settings could not be read, using the default shortcuts:', e);
      }
      if (!alive) return;
      const controller = createVoiceEntryController({
        shell: {
          setPttShortcut: (accelerator) => invoke<void>('voice_set_ptt_shortcut', { accelerator }),
          setStopShortcut: (active, accelerator) => invoke<void>('voice_set_stop_shortcut', { active, accelerator }),
          showOverlay: () => invoke<void>('voice_overlay_show'),
          hideOverlay: () => invoke<void>('voice_overlay_hide'),
          pushOverlayState: (state) => emitTo(OVERLAY_LABEL, OVERLAY_STATE_EVENT, state),
        },
        recorder: {
          start: () => { void recorderRef.current.startRecording(); },
          stop: () => { void recorderRef.current.stopRecording(); },
        },
        voice: { getSessionId: getVoiceSessionId, recordSessionId: recordVoiceSessionId, send: sendToVoiceSession },
      }, shortcuts);
      controllerRef.current = controller;
      await controller.start();
      if (!alive) { void controller.dispose(); return; }

      sessionEvents.start();
      offs.push(sessionEvents.subscribe((ev) => controller.onEnvelope(ev as unknown as HubEnvelope)));
      keep(listen<{ state: 'pressed' | 'released' }>(PTT_EVENT, (e) => controller.onPtt(e.payload.state)));
      keep(listen(STOP_PRESSED_EVENT, () => controller.onStopPressed()));
      keep(listen(OVERLAY_STOP_EVENT, () => controller.onOverlayStop()));
      keep(listen(OVERLAY_DISMISS_EVENT, () => controller.onOverlayDismiss()));
      keep(listen(OVERLAY_READY_EVENT, () => controller.onOverlayReady()));
      const onShortcuts = (e: Event) => {
        const d = (e as CustomEvent<ShortcutsChangedDetail>).detail;
        controller.applyShortcuts({ ptt: d.ptt, stop: d.stop }).then(
          () => d.done?.(null),
          (err) => d.done?.(err instanceof Error ? err.message : String(err)),
        );
      };
      window.addEventListener(SHORTCUTS_CHANGED_EVENT, onShortcuts);
      offs.push(() => window.removeEventListener(SHORTCUTS_CHANGED_EVENT, onShortcuts));
    })();

    return () => {
      alive = false;
      offs.forEach((off) => off());
      void controllerRef.current?.dispose();
      controllerRef.current = null;
    };
  }, []);

  return null;
}
