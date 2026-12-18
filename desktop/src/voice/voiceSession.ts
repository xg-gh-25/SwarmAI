/**
 * The fixed Voice session (design docs/design/2026-12-18-computer-use.md §3.5): every
 * push-to-talk transcript is sent to it as a user message, so each voice task can be looked at
 * again there, and no tab the person is using is taken over. A chat session gets its id from its
 * first turn, so the first transcript makes it (no session id → `session_start`) and the id is
 * recorded with the backend (`PUT /api/voice/session`, core/voice_session); later transcripts
 * reuse it. A session the person deleted reads as none, and the next transcript makes a new one.
 *
 * The turn runs like any chat turn (POST /api/chat/stream); its answer reaches the window on the
 * session events hub like any session's (services/sessionEvents), which is where the voice entry
 * reads it. This stream is read only for the new session's id and a send that failed.
 *
 * @module voice/voiceSession
 */
import api from '../services/api';
import { chatService } from '../services/chat';
import type { StreamEvent } from '../types';

/** The agent a voice task runs under: the default agent, as a new chat tab does. */
export const VOICE_AGENT_ID = 'default';

export async function getVoiceSessionId(): Promise<string | null> {
  const res = await api.get<{ session_id: string | null }>('/voice/session');
  return typeof res.data?.session_id === 'string' ? res.data.session_id : null;
}

export async function recordVoiceSessionId(sessionId: string): Promise<void> {
  await api.put('/voice/session', { session_id: sessionId });
}

export interface VoiceSendHandlers {
  /** the session the turn runs in (its id from `session_start`) */
  onSession(sessionId: string): void;
  /** the session was busy: the message waits in its queue and runs when the session is free */
  onQueued(): void;
  /** the message joined the turn already running (a steer): that turn's answer is its answer */
  onSteered(): void;
  /** the send failed */
  onError(message: string): void;
  /** the send's own stream ended: completed (`disconnected` false), or closed early without its
   *  end mark (true: the backend may still be running the turn) */
  onDone(disconnected: boolean): void;
}

/** A new send's client id. The turn it opens carries `<id>-asst` as its envelopes'
 *  `turnClientId` (backend SessionRouter), which is how the voice entry knows its own answer. */
export function newVoiceClientId(): string {
  return `voice-${crypto.randomUUID()}`;
}

/** Send `text` to the Voice session (`sessionId`, or a new session when null). Returns abort. */
export function sendToVoiceSession(text: string, sessionId: string | null, clientId: string,
                                   handlers: VoiceSendHandlers): () => void {
  return chatService.streamChat(
    {
      agentId: VOICE_AGENT_ID,
      message: text,
      sessionId: sessionId ?? undefined,
      enableSkills: true,
      enableMCP: true,
      clientId,
    },
    (ev: StreamEvent) => {
      if (ev.type === 'session_start' && ev.sessionId) {
        handlers.onSession(ev.sessionId);
      } else if (ev.type === 'accepted' && (ev as { steer?: boolean }).steer) {
        handlers.onSteered();
      } else if (ev.type === 'accepted' && (ev as { queued?: boolean }).queued) {
        handlers.onQueued();
      } else if (ev.type === 'error') {
        // a busy session keeps the message server-side and runs it later: not a failure
        if (typeof ev.pendingSeq === 'number') handlers.onQueued();
        else handlers.onError(ev.message || ev.error || ev.code || 'voice.overlay.failed');
      }
    },
    (err: Error) => handlers.onError(err.message),
    () => handlers.onDone(false),
    () => handlers.onDone(true),
  );
}
