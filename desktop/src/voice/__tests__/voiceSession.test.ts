/**
 * voiceSession maps the chat stream to the voice entry's handlers. The controller tells a dropped
 * making stream (the backend may still run the turn: wait for it on the hub) from one that
 * completed without a session (give the session to the next send), so a dropped stream must
 * arrive as onDone(true) and a completed one as onDone(false), never mixed up.
 */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { StreamEvent } from '../../types';

type Cb = (...a: unknown[]) => void;
const calls: Array<{ request: Record<string, unknown>; onMessage: (e: StreamEvent) => void; onError: Cb; onComplete: Cb; onDisconnect: Cb }> = [];
vi.mock('../../services/chat', () => ({
  chatService: {
    streamChat: (request: Record<string, unknown>, onMessage: (e: StreamEvent) => void, onError: Cb, onComplete: Cb, onDisconnect: Cb) => {
      calls.push({ request, onMessage, onError, onComplete, onDisconnect });
      return () => {};
    },
  },
}));
vi.mock('../../services/api', () => ({ default: { get: vi.fn(), put: vi.fn() } }));

import { sendToVoiceSession, type VoiceSendHandlers } from '../voiceSession';

function handlers(): VoiceSendHandlers & Record<string, ReturnType<typeof vi.fn>> {
  return { onSession: vi.fn(), onQueued: vi.fn(), onSteered: vi.fn(), onError: vi.fn(), onDone: vi.fn() };
}

describe('sendToVoiceSession', () => {
  beforeEach(() => { calls.length = 0; });

  it('sends the transcript to the session with the given client id', () => {
    sendToVoiceSession('open Notes', 'v1', 'voice-abc', handlers());
    expect(calls[0].request).toMatchObject({ agentId: 'default', message: 'open Notes', sessionId: 'v1', clientId: 'voice-abc' });
    sendToVoiceSession('first', null, 'voice-def', handlers());
    expect(calls[1].request.sessionId).toBeUndefined();          // a new session
  });

  it('a completed stream is onDone(false), a dropped one onDone(true)', () => {
    const h1 = handlers();
    sendToVoiceSession('a', null, 'c1', h1);
    calls[0].onComplete();
    expect(h1.onDone).toHaveBeenCalledWith(false);
    const h2 = handlers();
    sendToVoiceSession('b', null, 'c2', h2);
    calls[1].onDisconnect();
    expect(h2.onDone).toHaveBeenCalledWith(true);
  });

  it('maps session_start, a steer, a queue and errors', () => {
    const h = handlers();
    sendToVoiceSession('a', null, 'c1', h);
    const { onMessage, onError } = calls[0];
    onMessage({ type: 'session_start', sessionId: 's9' } as StreamEvent);
    onMessage({ type: 'accepted', steer: true } as unknown as StreamEvent);
    onMessage({ type: 'accepted', queued: true } as unknown as StreamEvent);
    onMessage({ type: 'error', code: 'SESSION_BUSY', pendingSeq: 3 } as StreamEvent);
    onMessage({ type: 'error', message: 'Agent execution failed' } as StreamEvent);
    onError(new Error('network down'));
    expect(h.onSession).toHaveBeenCalledWith('s9');
    expect(h.onSteered).toHaveBeenCalledTimes(1);
    expect(h.onQueued).toHaveBeenCalledTimes(2);                 // accepted+queued, and a busy send kept server-side
    expect(h.onError.mock.calls.map((c) => c[0])).toEqual(['Agent execution failed', 'network down']);
  });
});
