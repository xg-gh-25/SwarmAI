/**
 * The voice entry's controller in the main window (design docs/design/2026-12-18-computer-use.md
 * §3.5). It joins the parts, and keeps no state of its own beyond them:
 *
 * - the shell's push-to-talk key (`voice-ptt` pressed / released) → the recorder (the same
 *   capture as the voice conversation mode, hooks/useVoiceRecorder) → `POST /api/chat/transcribe`
 *   → the transcript sent to the fixed Voice session (voice/voiceSession);
 * - the session events hub: `computer_lease` events from ANY session (voice/computerLease) → the
 *   stop shortcut's lifecycle (voice/stopShortcut) and the overlay's "operating <app>"; the Voice
 *   session's turn that answers the current task (its own `turnClientId`, or the turn that ends
 *   the last voice send still running) → the overlay's result at that turn's `turn_end`;
 * - the overlay state (voice/overlayState) → the overlay window, shown while there is something
 *   to show and hidden after a finished task has been on screen for `dismissAfterMs`.
 *
 * Everything outside (the shell, the recorder, the backend) comes in as `deps`, so the whole
 * flow runs in tests without Tauri.
 *
 * @module voice/voiceEntryController
 */
import { parseComputerLease } from './computerLease';
import {
  INITIAL_OVERLAY_STATE,
  overlayVisible,
  reduceOverlay,
  type VoiceOverlayEvent,
  type VoiceOverlayState,
} from './overlayState';
import { createStopShortcutLifecycle, type StopShortcutLifecycle } from './stopShortcut';
import { newVoiceClientId, type VoiceSendHandlers } from './voiceSession';

export interface VoiceShortcuts {
  ptt: string;
  stop: string;
}

export const DEFAULT_SHORTCUTS: VoiceShortcuts = { ptt: 'Alt+Shift+Space', stop: 'Alt+Shift+Escape' };

export interface VoiceEntryDeps {
  shell: {
    setPttShortcut(accelerator: string): Promise<void>;
    setStopShortcut(active: boolean, accelerator: string): Promise<void>;
    showOverlay(): Promise<void>;
    hideOverlay(): Promise<void>;
    pushOverlayState(state: VoiceOverlayState): Promise<void>;
  };
  recorder: { start(): void; stop(): void };
  voice: {
    getSessionId(): Promise<string | null>;
    recordSessionId(sessionId: string): Promise<void>;
    send(text: string, sessionId: string | null, clientId: string, handlers: VoiceSendHandlers): () => void;
  };
  /** a send's client id (voiceSession.newVoiceClientId) */
  newClientId?: () => string;
  setTimer?: (fn: () => void, ms: number) => unknown;
  clearTimer?: (handle: unknown) => void;
  /** how long a finished task stays on screen (ms) */
  dismissAfterMs?: number;
  /** how long the hub is watched for a new session whose making stream dropped (ms) */
  creationWaitMs?: number;
  warn?: (message: string) => void;
}

/** One envelope of the session events hub (services/sessionEvents.SessionEnvelope), as read here. */
export interface HubEnvelope {
  type: string;
  sessionId?: string;
  /** `<client id>-asst` of the send that opened the turn (backend SessionRouter) */
  turnClientId?: string;
  content?: Array<{ type?: string; text?: string }>;
  message?: string;
  error?: string;
  [key: string]: unknown;
}

export interface VoiceEntryController {
  /** register the talk key, clear a stop key a previous page load may have left */
  start(): Promise<void>;
  dispose(): Promise<void>;
  onPtt(state: 'pressed' | 'released'): void;
  onTranscript(text: string): void;
  onRecordingError(message: string): void;
  onEnvelope(ev: HubEnvelope): void;
  /** the shell's stop shortcut was pressed (it already called the backend) */
  onStopPressed(): void;
  /** the overlay's Stop button (it calls the backend itself) */
  onOverlayStop(): void;
  onOverlayDismiss(): void;
  /** the overlay window (re)loaded: send it the current state */
  onOverlayReady(): void;
  applyShortcuts(next: VoiceShortcuts): Promise<void>;
  getState(): VoiceOverlayState;
  stopShortcut(): StopShortcutLifecycle;
  voiceSessionId(): string | null;
}

function textOf(ev: HubEnvelope): string {
  return (ev.content ?? [])
    .filter((b) => b && b.type === 'text' && typeof b.text === 'string')
    .map((b) => b.text as string)
    .join('')
    .trim();
}

export function createVoiceEntryController(deps: VoiceEntryDeps, shortcuts: VoiceShortcuts): VoiceEntryController {
  const setTimer = deps.setTimer ?? ((fn, ms) => setTimeout(fn, ms));
  const clearTimer = deps.clearTimer ?? ((h) => clearTimeout(h as ReturnType<typeof setTimeout>));
  const dismissAfterMs = deps.dismissAfterMs ?? 8000;
  const creationWaitMs = deps.creationWaitMs ?? 30000;
  const warn = deps.warn ?? ((m: string) => console.warn(`[voice] ${m}`));

  let state: VoiceOverlayState = INITIAL_OVERLAY_STATE;
  let current = { ...shortcuts };
  let shown = false;
  let dismissTimer: unknown = null;
  const newClientId = deps.newClientId ?? newVoiceClientId;
  let sessionId: string | null = null;
  let sessionKnown = false;      // the backend was asked for the recorded Voice session
  // a send without a session id is making the Voice session: later sends wait for its id, so
  // two quick first commands never make two sessions
  let creating: Promise<string | null> | null = null;
  let settleCreating: ((id: string | null) => void) | null = null;
  // the client id of the send making the session: its turn's hub envelopes carry
  // `<id>-asst`, which finds the new session even when that send's own stream dropped
  let creatorClientId: string | null = null;
  // which answer is the current task's: its own turn (`<taskClientId>-asst`), or, when the turn
  // carries another key (a queued message drained later, a steer into a running turn), the
  // answer that ends the last of the voice sends still running (`outstanding`)
  let taskClientId: string | null = null;
  let outstanding = 0;
  let turnText = '';
  let turnError: string | null = null;
  let abortSend: (() => void) | null = null;
  const lifecycle = createStopShortcutLifecycle({ setStopShortcut: deps.shell.setStopShortcut }, current.stop);

  const push = () => {
    deps.shell.pushOverlayState(state).catch((e) => warn(`overlay state: ${e}`));
    const visible = overlayVisible(state);
    if (visible !== shown) {
      shown = visible;
      (visible ? deps.shell.showOverlay() : deps.shell.hideOverlay()).catch((e) => warn(`overlay: ${e}`));
    }
  };

  const dispatch = (ev: VoiceOverlayEvent) => {
    const next = reduceOverlay(state, ev);
    if (next === state) return;
    state = next;
    if (dismissTimer !== null) {
      clearTimer(dismissTimer);
      dismissTimer = null;
    }
    if (state.phase === 'done' || state.phase === 'error') {
      dismissTimer = setTimer(() => {
        dismissTimer = null;
        dispatch({ type: 'dismiss' });
      }, dismissAfterMs);
    }
    push();
  };

  const knownSession = async (): Promise<string | null> => {
    if (!sessionKnown) {
      try {
        sessionId = await deps.voice.getSessionId();
      } catch (e) {
        warn(`reading the Voice session failed, a new one is made: ${e}`);
        sessionId = null;
      }
      sessionKnown = true;
    }
    return sessionId;
  };

  /** The session a send goes to: the Voice session, or null for the one send that makes it.
   *  A send that waited for a making send that failed tries again: the first of them makes the
   *  session and the rest wait for it, so a failure never splits into several sessions. */
  const sessionForSend = async (): Promise<string | null> => {
    const known = await knownSession();
    if (known) return known;
    while (creating) {
      const id = await creating;
      if (id) return id;
    }
    if (sessionId) return sessionId;
    creating = new Promise((resolve) => { settleCreating = resolve; });
    return null;
  };
  const settleCreation = (id: string | null) => {
    creatorClientId = null;
    settleCreating?.(id);
    settleCreating = null;
    creating = null;
  };

  /** The Voice session is `id` (from the making send's session_start, or its turn on the hub). */
  const sessionMade = (id: string) => {
    if (creatorClientId !== null) settleCreation(id);
    if (id === sessionId) return;
    sessionId = id;
    deps.voice.recordSessionId(id).catch((e) => warn(`recording the Voice session failed: ${e}`));
  };

  /** The making send `clientId` ended with no session: the next waiting send makes it. */
  const creationFailed = (clientId: string) => {
    if (creatorClientId !== clientId) return;
    settleCreation(null);
    outstanding = Math.max(0, outstanding - 1);
    if (taskClientId === clientId) dispatch({ type: 'failed', message: 'voice.overlay.failed' });
  };

  /** Say on the overlay when an app is operated and the system refused the stop shortcut. */
  const noteStopKey = () => dispatch({ type: 'stop_key', refused: lifecycle.refusedKey() });

  const turnEnded = (ev: HubEnvelope): boolean => {
    const mine = taskClientId !== null && ev.turnClientId === `${taskClientId}-asst`;
    outstanding = Math.max(0, outstanding - 1);
    return mine || outstanding === 0;
  };

  return {
    async start() {
      try {
        await deps.shell.setPttShortcut(current.ptt);
      } catch (e) {
        warn(`the push-to-talk shortcut ${current.ptt} could not be registered: ${e}`);
      }
      await lifecycle.reset();
    },
    async dispose() {
      abortSend?.();
      abortSend = null;
      if (dismissTimer !== null) clearTimer(dismissTimer);
      await lifecycle.reset();
    },
    onPtt(key) {
      if (key === 'pressed') {
        if (state.phase === 'listening') return;          // a key repeat
        dispatch({ type: 'ptt_pressed' });
        deps.recorder.start();
      } else if (state.phase === 'listening') {
        dispatch({ type: 'ptt_released' });
        deps.recorder.stop();
      }
    },
    onTranscript(text) {
      const said = text.trim();
      if (!said) {
        dispatch({ type: 'failed', message: 'voice.overlay.noSpeech' });   // an i18n key: the overlay translates it
        return;
      }
      dispatch({ type: 'transcript', text: said });
      turnText = '';
      const clientId = newClientId();
      taskClientId = clientId;
      outstanding += 1;
      void (async () => {
        const sid = await sessionForSend();
        if (sid === null) creatorClientId = clientId;
        abortSend = deps.voice.send(said, sid, clientId, {
          onSession: (id) => sessionMade(id),
          onSteered: () => { outstanding = Math.max(0, outstanding - 1); },
          onError: (message) => {
            if (creatorClientId === clientId) settleCreation(null);
            outstanding = Math.max(0, outstanding - 1);
            if (taskClientId === clientId) dispatch({ type: 'failed', message });
          },
          onDone: (disconnected) => {
            if (creatorClientId !== clientId) return;      // it has its session (or failed already)
            if (!disconnected) { creationFailed(clientId); return; }
            // the stream dropped before session_start, but the backend may still run the turn:
            // its envelopes on the hub name the session (onEnvelope); give up only if none come
            setTimer(() => creationFailed(clientId), creationWaitMs);
          },
        });
      })();
    },
    onRecordingError(message) {
      dispatch({ type: 'failed', message });
    },
    onEnvelope(ev) {
      if (creatorClientId !== null && ev.sessionId && ev.turnClientId === `${creatorClientId}-asst`) {
        sessionMade(ev.sessionId);                    // the making send's turn: that is the session
      }
      const lease = parseComputerLease(ev);
      if (lease) {
        void lifecycle.apply(lease).then(noteStopKey);
        dispatch(lease.state === 'active'
          ? { type: 'lease_active', app: lease.app, sessionId: lease.sessionId }
          : { type: 'lease_ended', sessionId: lease.sessionId });
        return;
      }
      if (!sessionId || ev.sessionId !== sessionId) return;
      // a turn of the Voice session: its last assistant text (or its error) is its answer, read
      // at its turn_end (every started turn publishes exactly one, backend SessionRouter)
      if (ev.type === 'turn_start') {
        turnText = '';
        turnError = null;
      } else if (ev.type === 'assistant') {
        const text = textOf(ev);
        if (text) turnText = text;
      } else if (ev.type === 'error') {
        turnError = ev.message || ev.error || 'voice.overlay.failed';
      } else if (ev.type === 'turn_end') {
        const text = turnText;
        const error = turnError;
        turnText = '';
        turnError = null;
        if (!turnEnded(ev) || state.phase !== 'working') return;
        dispatch(error && !text ? { type: 'failed', message: error } : { type: 'result', text });
      }
    },
    onStopPressed() {
      dispatch({ type: 'stop_requested' });
    },
    onOverlayStop() {
      dispatch({ type: 'stop_requested' });
    },
    onOverlayDismiss() {
      dispatch({ type: 'dismiss' });
    },
    onOverlayReady() {
      push();
    },
    async applyShortcuts(next) {
      if (next.ptt !== current.ptt) {
        await deps.shell.setPttShortcut(next.ptt);   // throws to the caller (Settings shows why)
      }
      current = { ...current, ptt: next.ptt };
      try {
        await lifecycle.setAccelerator(next.stop);   // the same, while an app is operated
        current = { ...next };
      } finally {
        noteStopKey();
      }
    },
    getState: () => state,
    stopShortcut: () => lifecycle,
    voiceSessionId: () => sessionId,
  };
}
