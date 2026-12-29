/**
 * The voice overlay's state machine (design docs/design/2026-12-18-computer-use.md §3.5):
 * listening → recognised text → "operating <app>" (from `computer_lease`) → result, with Stop
 * while an app is operated.
 *
 * Two parts move apart: the voice task (`phase`: what the person said and what came of it) and
 * the lease (`lease`: an app SwarmAI operates now, from any session, not only the Voice session).
 * Pressing the talk key starts a new task without forgetting an operation in progress, and a
 * lease ending never erases the task's result.
 *
 * The main window owns this state (it records, sends and hears the events) and sends it to the
 * overlay window, which only renders it (`describe`) and asks for Stop / dismiss.
 *
 * @module voice/overlayState
 */

export type VoicePhase =
  | 'idle'          // nothing to show for the voice task
  | 'listening'     // the talk key is held
  | 'transcribing'  // released: the recording is being turned into text
  | 'working'       // the text was sent to the Voice session; its turn runs
  | 'done'          // the turn answered
  | 'error';        // recording, transcription or the send failed

export interface VoiceOverlayState {
  phase: VoicePhase;
  /** what the person said (recognised text) */
  transcript: string | null;
  /** the Voice session's answer to it */
  result: string | null;
  /** why the task failed (phase 'error') */
  error: string | null;
  /** an app SwarmAI operates now, or null */
  lease: { app: string | null; sessionId: string | null } | null;
  /** Stop was asked for and the lease has not ended yet */
  stopping: boolean;
  /** the stop shortcut the system refused to register (another app holds it), or null */
  stopKeyRefused: string | null;
}

export type VoiceOverlayEvent =
  | { type: 'ptt_pressed' }
  | { type: 'ptt_released' }
  | { type: 'transcript'; text: string }
  | { type: 'failed'; message: string }
  | { type: 'result'; text: string }
  | { type: 'lease_active'; app: string | null; sessionId: string | null }
  | { type: 'lease_ended'; sessionId: string | null }
  | { type: 'stop_requested' }
  /** the shell was asked for the stop shortcut: the one it refused, or null */
  | { type: 'stop_key'; refused: string | null }
  | { type: 'dismiss' };

export const INITIAL_OVERLAY_STATE: VoiceOverlayState = {
  phase: 'idle',
  transcript: null,
  result: null,
  error: null,
  lease: null,
  stopping: false,
  stopKeyRefused: null,
};

export function reduceOverlay(s: VoiceOverlayState, ev: VoiceOverlayEvent): VoiceOverlayState {
  switch (ev.type) {
    case 'ptt_pressed':
      return { ...s, phase: 'listening', transcript: null, result: null, error: null };
    case 'ptt_released':
      return s.phase === 'listening' ? { ...s, phase: 'transcribing' } : s;
    case 'transcript':
      return s.phase === 'transcribing' || s.phase === 'listening'
        ? { ...s, phase: 'working', transcript: ev.text, error: null }
        : s;
    case 'failed':
      return s.phase === 'idle' || s.phase === 'done' ? s : { ...s, phase: 'error', error: ev.message };
    case 'result':
      return s.phase === 'working' ? { ...s, phase: 'done', result: ev.text } : s;
    case 'lease_active':
      return { ...s, lease: { app: ev.app, sessionId: ev.sessionId }, stopping: false };
    case 'lease_ended':
      // an `ended` naming another session than the lease shown leaves it (that one ended earlier)
      if (!s.lease) return s;
      if (ev.sessionId && s.lease.sessionId && ev.sessionId !== s.lease.sessionId) return s;
      return { ...s, lease: null, stopping: false };
    case 'stop_requested':
      return s.lease ? { ...s, stopping: true } : s;
    case 'stop_key':
      return ev.refused === s.stopKeyRefused ? s : { ...s, stopKeyRefused: ev.refused };
    case 'dismiss':
      // the task's line goes; an operation in progress stays on screen with its Stop
      return { ...s, phase: 'idle', transcript: null, result: null, error: null };
    default:
      return s;
  }
}

/** Whether the overlay window is shown. */
export function overlayVisible(s: VoiceOverlayState): boolean {
  return s.phase !== 'idle' || s.lease !== null;
}

/** What the overlay shows: i18n keys (voice.overlay.*) with their values, and whether Stop is offered. */
export interface OverlayView {
  statusKey: string;
  statusValues: Record<string, string>;
  /** the recognised text, the result or the error, shown under the status */
  detail: string | null;
  showStop: boolean;
  stopping: boolean;
}

export function describe(s: VoiceOverlayState): OverlayView {
  const showStop = s.lease !== null;
  if (s.lease) {
    return {
      statusKey: s.stopping ? 'voice.overlay.stopping' : (s.lease.app ? 'voice.overlay.operating' : 'voice.overlay.operatingUnknown'),
      statusValues: { app: s.lease.app ?? '' },
      detail: s.transcript,
      showStop,
      stopping: s.stopping,
    };
  }
  switch (s.phase) {
    case 'listening':
      return { statusKey: 'voice.overlay.listening', statusValues: {}, detail: null, showStop, stopping: false };
    case 'transcribing':
      return { statusKey: 'voice.overlay.transcribing', statusValues: {}, detail: null, showStop, stopping: false };
    case 'working':
      return { statusKey: 'voice.overlay.heard', statusValues: {}, detail: s.transcript, showStop, stopping: false };
    case 'done':
      return { statusKey: 'voice.overlay.done', statusValues: {}, detail: s.result || s.transcript, showStop, stopping: false };
    case 'error':
      return { statusKey: 'voice.overlay.failed', statusValues: {}, detail: s.error, showStop, stopping: false };
    default:
      return { statusKey: 'voice.overlay.idle', statusValues: {}, detail: null, showStop, stopping: false };
  }
}
