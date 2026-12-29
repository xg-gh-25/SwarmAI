/**
 * The voice entry end to end, without Tauri (design 2026-12-18-computer-use §3.5): the talk key
 * drives the recorder, every transcript goes to the one Voice session (made on first use, reused
 * after), lease events from any session drive the stop shortcut and the overlay, and the Voice
 * session's turn becomes the overlay's result.
 */
import { describe, expect, it, vi } from 'vitest';
import { createVoiceEntryController, type VoiceEntryDeps } from '../voiceEntryController';
import type { VoiceSendHandlers } from '../voiceSession';

function setup(recorded: string | null = null) {
  const shell = {
    setPttShortcut: vi.fn(async () => {}),
    setStopShortcut: vi.fn(async () => {}),
    showOverlay: vi.fn(async () => {}),
    hideOverlay: vi.fn(async () => {}),
    pushOverlayState: vi.fn(async () => {}),
  };
  const recorder = { start: vi.fn(), stop: vi.fn() };
  const sends: Array<{ text: string; sessionId: string | null; clientId: string; h: VoiceSendHandlers }> = [];
  const voice = {
    getSessionId: vi.fn(async () => recorded),
    recordSessionId: vi.fn(async () => {}),
    send: vi.fn((text: string, sessionId: string | null, clientId: string, h: VoiceSendHandlers) => { sends.push({ text, sessionId, clientId, h }); return () => {}; }),
  };
  const timers: Array<() => void> = [];
  let n = 0;
  const deps: VoiceEntryDeps = { shell, recorder, voice, newClientId: () => `voice-${++n}`, setTimer: (fn) => { timers.push(fn); return timers.length; }, clearTimer: () => {}, warn: () => {} };
  const c = createVoiceEntryController(deps, { ptt: 'Alt+Shift+Space', stop: 'Alt+Shift+Escape' });
  return { c, shell, recorder, voice, sends, timers };
}

const flush = () => new Promise((r) => setTimeout(r, 0));

describe('voice entry controller', () => {
  it('start registers the talk key and clears a stop key left from a previous page load', async () => {
    const { c, shell } = setup();
    await c.start();
    expect(shell.setPttShortcut).toHaveBeenCalledWith('Alt+Shift+Space');
    expect(shell.setStopShortcut).toHaveBeenCalledWith(false, 'Alt+Shift+Escape');
  });

  it('hold to talk: pressed starts the recorder and shows the overlay, released stops it', async () => {
    const { c, recorder, shell } = setup();
    c.onPtt('pressed');
    c.onPtt('pressed');                                    // key repeat
    expect(recorder.start).toHaveBeenCalledTimes(1);
    expect(shell.showOverlay).toHaveBeenCalledTimes(1);
    c.onPtt('released');
    expect(recorder.stop).toHaveBeenCalledTimes(1);
    expect(c.getState().phase).toBe('transcribing');
  });

  it('the first transcript makes the Voice session, the next ones reuse it', async () => {
    const { c, voice, sends } = setup(null);
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('在 Notes 里新建一条');
    await flush();
    expect(sends[0]).toMatchObject({ text: '在 Notes 里新建一条', sessionId: null });
    sends[0].h.onSession('voice-1');
    expect(voice.recordSessionId).toHaveBeenCalledWith('voice-1');
    expect(c.voiceSessionId()).toBe('voice-1');

    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('再写一句');
    await flush();
    expect(sends[1]).toMatchObject({ text: '再写一句', sessionId: 'voice-1' });
    sends[1].h.onSession('voice-1');
    expect(voice.recordSessionId).toHaveBeenCalledTimes(1);
    expect(voice.getSessionId).toHaveBeenCalledTimes(1);
  });

  it('a recorded Voice session is reused from the start', async () => {
    const { c, sends } = setup('voice-old');
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('hello');
    await flush();
    expect(sends[0].sessionId).toBe('voice-old');
  });

  it('lease events from the hub drive the stop shortcut and the overlay; the Voice turn gives the result', async () => {
    const { c, shell, sends, timers } = setup('voice-1');
    await c.start();
    shell.setStopShortcut.mockClear();
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('open Notes and write X');
    await flush();
    expect(sends).toHaveLength(1);

    c.onEnvelope({ type: 'computer_lease', state: 'active', app: 'Notes', session_id: 'voice-1', sessionId: 'voice-1' });
    await flush();
    expect(shell.setStopShortcut).toHaveBeenLastCalledWith(true, 'Alt+Shift+Escape');
    expect(c.stopShortcut().isRegistered()).toBe(true);
    expect(c.getState().lease).toEqual({ app: 'Notes', sessionId: 'voice-1' });

    c.onStopPressed();
    expect(c.getState().stopping).toBe(true);

    c.onEnvelope({ type: 'computer_lease', state: 'ended', sessionId: 'voice-1' });
    await flush();
    expect(shell.setStopShortcut).toHaveBeenLastCalledWith(false, 'Alt+Shift+Escape');
    expect(c.stopShortcut().isRegistered()).toBe(false);

    // another session's answer is not this task's result
    c.onEnvelope({ type: 'turn_end', sessionId: 'tab-9' });
    expect(c.getState().phase).toBe('working');
    c.onEnvelope({ type: 'turn_start', sessionId: 'voice-1', turnClientId: 'voice-1-asst' });
    c.onEnvelope({ type: 'assistant', sessionId: 'voice-1', content: [{ type: 'text', text: 'Created the note.' }] });
    c.onEnvelope({ type: 'result', sessionId: 'voice-1', turnClientId: 'voice-1-asst' });
    expect(c.getState().phase).toBe('working');                  // the answer is read at turn_end
    c.onEnvelope({ type: 'turn_end', sessionId: 'voice-1', turnClientId: 'voice-1-asst' });
    expect(c.getState()).toMatchObject({ phase: 'done', result: 'Created the note.' });

    // the finished task leaves the screen after a while
    timers[timers.length - 1]();
    expect(c.getState().phase).toBe('idle');
    expect(shell.hideOverlay).toHaveBeenCalled();
  });

  it('a lease from a typed tab registers the stop key too, and only during the lease', async () => {
    const { c, shell } = setup();
    await c.start();
    c.onEnvelope({ type: 'computer_lease', state: 'active', app: 'Slack', session_id: 'tab-1' });
    await flush();
    expect(c.stopShortcut().isRegistered()).toBe(true);
    expect(shell.showOverlay).toHaveBeenCalled();
    c.onEnvelope({ type: 'computer_lease', state: 'ended', session_id: 'tab-1' });
    await flush();
    expect(c.stopShortcut().isRegistered()).toBe(false);
    expect(shell.hideOverlay).toHaveBeenCalled();
  });

  it('a second command spoken while the first still runs shows its own answer, not the first one', async () => {
    const { c, sends } = setup('v');
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('first');
    await flush();
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('second');
    await flush();
    expect(sends.map((x) => x.clientId)).toEqual(['voice-1', 'voice-2']);
    // the first turn ends now: it is not the second command's answer
    c.onEnvelope({ type: 'turn_start', sessionId: 'v', turnClientId: 'voice-1-asst' });
    c.onEnvelope({ type: 'assistant', sessionId: 'v', turnClientId: 'voice-1-asst', content: [{ type: 'text', text: 'first answer' }] });
    c.onEnvelope({ type: 'turn_end', sessionId: 'v', turnClientId: 'voice-1-asst' });
    expect(c.getState()).toMatchObject({ phase: 'working', transcript: 'second' });
    // the queued second message runs as a drained turn under another key: it ends the last send
    c.onEnvelope({ type: 'turn_start', sessionId: 'v', turnClientId: 'drain-x-asst' });
    c.onEnvelope({ type: 'assistant', sessionId: 'v', turnClientId: 'drain-x-asst', content: [{ type: 'text', text: 'second answer' }] });
    c.onEnvelope({ type: 'turn_end', sessionId: 'v', turnClientId: 'drain-x-asst' });
    expect(c.getState()).toMatchObject({ phase: 'done', result: 'second answer' });
  });

  it('a steer into the running turn takes that turn\'s answer', async () => {
    const { c, sends } = setup('v');
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('first');
    await flush();
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('also do this');
    await flush();
    sends[1].h.onSteered();
    c.onEnvelope({ type: 'assistant', sessionId: 'v', turnClientId: 'voice-1-asst', content: [{ type: 'text', text: 'both done' }] });
    c.onEnvelope({ type: 'turn_end', sessionId: 'v', turnClientId: 'voice-1-asst' });
    expect(c.getState()).toMatchObject({ phase: 'done', result: 'both done' });
  });

  it('a turn that ends in an error shows it', async () => {
    const { c } = setup('v');
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('do it');
    await flush();
    c.onEnvelope({ type: 'error', sessionId: 'v', turnClientId: 'voice-1-asst', message: 'Agent execution failed' });
    c.onEnvelope({ type: 'turn_end', sessionId: 'v', turnClientId: 'voice-1-asst' });
    expect(c.getState()).toMatchObject({ phase: 'error', error: 'Agent execution failed' });
  });

  it('two quick first commands make one Voice session', async () => {
    const { c, sends, voice } = setup(null);
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('one');
    await flush();
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('two');
    await flush();
    expect(sends).toHaveLength(1);                                   // the second waits for the session
    sends[0].h.onSession('voice-new');
    await flush();
    expect(sends[1]).toMatchObject({ text: 'two', sessionId: 'voice-new' });
    expect(voice.recordSessionId).toHaveBeenCalledTimes(1);
  });

  it('a making send whose stream ends without a session frees the next send to make it', async () => {
    const { c, sends } = setup(null);
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('one');
    await flush();
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('two');
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('three');
    await flush();
    expect(sends).toHaveLength(1);
    sends[0].h.onDone(false);                                        // completed: no session_start, no error
    await flush();
    expect(sends).toHaveLength(2);                                   // one of the waiters makes it, alone
    expect(sends[1].sessionId).toBeNull();
    sends[1].h.onSession('voice-made');
    await flush();
    expect(sends).toHaveLength(3);
    expect(sends[2].sessionId).toBe('voice-made');
  });

  it('a stream that ends after its session started changes nothing', async () => {
    const { c, sends } = setup(null);
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('one');
    await flush();
    sends[0].h.onSession('voice-1');
    sends[0].h.onDone(false);
    expect(c.getState().phase).toBe('working');
  });

  it('a making stream that drops before session_start finds the session on the hub', async () => {
    const { c, sends, voice, timers } = setup(null);
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('one');
    await flush();
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('two');
    await flush();
    sends[0].h.onDone(true);                                         // dropped: the backend may go on
    await flush();
    expect(sends).toHaveLength(1);                                   // the second still waits
    c.onEnvelope({ type: 'turn_start', sessionId: 'voice-late', turnClientId: 'voice-1-asst' });
    await flush();
    expect(c.voiceSessionId()).toBe('voice-late');
    expect(voice.recordSessionId).toHaveBeenCalledWith('voice-late');
    expect(sends[1]).toMatchObject({ text: 'two', sessionId: 'voice-late' });
    timers.forEach((t) => t());                                      // the give-up timer finds it settled
    expect(c.getState().phase).toBe('working');
  });

  it('a dropped making stream with no turn on the hub gives up after a while', async () => {
    const { c, sends, timers } = setup(null);
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('one');
    await flush();
    sends[0].h.onDone(true);
    expect(c.getState().phase).toBe('working');
    timers[timers.length - 1]();
    await flush();
    expect(c.getState()).toMatchObject({ phase: 'error', error: 'voice.overlay.failed' });
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('again');
    await flush();
    expect(sends[1].sessionId).toBeNull();                           // the next one makes it
  });

  it('dispose unregisters the stop key', async () => {
    const { c, shell } = setup();
    c.onEnvelope({ type: 'computer_lease', state: 'active', app: 'Notes', session_id: 's' });
    await flush();
    await c.dispose();
    expect(shell.setStopShortcut).toHaveBeenLastCalledWith(false, 'Alt+Shift+Escape');
    expect(c.stopShortcut().isRegistered()).toBe(false);
  });

  it('a send that fails, and an empty transcript, show as failed', async () => {
    const { c, sends } = setup('v');
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('   ');
    expect(c.getState()).toMatchObject({ phase: 'error', error: 'voice.overlay.noSpeech' });
    c.onPtt('pressed'); c.onPtt('released'); c.onTranscript('do it');
    await flush();
    sends[0].h.onError('Agent execution failed');
    expect(c.getState()).toMatchObject({ phase: 'error', error: 'Agent execution failed' });
  });

  it('new shortcuts: the talk key is re-registered, a refusal reaches the caller', async () => {
    const { c, shell } = setup();
    await c.applyShortcuts({ ptt: 'Alt+Shift+K', stop: 'Alt+Shift+Escape' });
    expect(shell.setPttShortcut).toHaveBeenLastCalledWith('Alt+Shift+K');
    shell.setPttShortcut.mockRejectedValueOnce(new Error('taken'));
    await expect(c.applyShortcuts({ ptt: 'Cmd+Space', stop: 'Alt+Shift+Escape' })).rejects.toThrow('taken');
  });

  it('a stop shortcut the system refuses is said while an app is operated, and gone once one is taken', async () => {
    const { c, shell } = setup();
    await c.start();
    expect(c.getState().stopKeyRefused).toBeNull();
    shell.setStopShortcut.mockRejectedValueOnce(new Error('taken by another app'));
    c.onEnvelope({ type: 'computer_lease', state: 'active', app: 'Notes', session_id: 's' });
    await flush();
    expect(c.getState().stopKeyRefused).toBe('Alt+Shift+Escape');
    // another one chosen in Settings meanwhile is registered at once
    await c.applyShortcuts({ ptt: 'Alt+Shift+Space', stop: 'Alt+Shift+J' });
    expect(shell.setStopShortcut).toHaveBeenLastCalledWith(true, 'Alt+Shift+J');
    expect(c.getState().stopKeyRefused).toBeNull();
    c.onEnvelope({ type: 'computer_lease', state: 'ended', session_id: 's' });
    await flush();
    // the next operation asks again: refused once is not refused for good
    shell.setStopShortcut.mockRejectedValueOnce(new Error('taken by another app'));
    c.onEnvelope({ type: 'computer_lease', state: 'active', app: 'Notes', session_id: 's' });
    await flush();
    expect(c.getState().stopKeyRefused).toBe('Alt+Shift+J');
    c.onEnvelope({ type: 'computer_lease', state: 'ended', session_id: 's' });
    await flush();
    expect(c.getState().stopKeyRefused).toBeNull();
  });

  it('a new stop shortcut refused while an app is operated reaches the caller, the one before stays', async () => {
    const { c, shell } = setup();
    c.onEnvelope({ type: 'computer_lease', state: 'active', app: 'Notes', session_id: 's' });
    await flush();
    shell.setStopShortcut.mockRejectedValueOnce(new Error('taken'));
    await expect(c.applyShortcuts({ ptt: 'Alt+Shift+Space', stop: 'Cmd+Space' })).rejects.toThrow('taken');
    expect(shell.setStopShortcut).toHaveBeenLastCalledWith(true, 'Alt+Shift+Escape');
    expect(c.stopShortcut().isRegistered()).toBe(true);
    expect(c.getState().stopKeyRefused).toBeNull();
  });
});
