/**
 * A stop that arrives while the microphone is still being opened (push to talk released during
 * getUserMedia: a quick tap, or the macOS permission prompt on first use) must not be lost: the
 * microphone is closed as soon as it opens and the caller hears why. Before, the stop found no
 * recorder, did nothing, and the recording then ran with nothing left to stop it.
 */
import { act, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useVoiceRecorder } from '../useVoiceRecorder';

vi.mock('../../services/chat', () => ({ transcribeAudio: vi.fn(async () => ({ transcript: 'x' })) }));

class FakeRecorder {
  static started = 0;
  state = 'inactive';
  mimeType = 'audio/webm';
  ondataavailable: ((e: { data: Blob }) => void) | null = null;
  onstop: (() => void) | null = null;
  onerror: (() => void) | null = null;
  static isTypeSupported() { return true; }
  start() { FakeRecorder.started += 1; this.state = 'recording'; }
  stop() { this.state = 'inactive'; this.onstop?.(); }
}

let resolveMic: (s: MediaStream) => void = () => {};
const trackStop = vi.fn();

beforeEach(() => {
  FakeRecorder.started = 0;
  trackStop.mockClear();
  vi.stubGlobal('MediaRecorder', FakeRecorder);
  Object.defineProperty(navigator, 'mediaDevices', {
    configurable: true,
    value: { getUserMedia: vi.fn(() => new Promise<MediaStream>((r) => { resolveMic = r; })) },
  });
});
afterEach(() => vi.unstubAllGlobals());

function stream(): MediaStream {
  const track = { stop: trackStop, onended: null };
  return { getTracks: () => [track], getAudioTracks: () => [track] } as unknown as MediaStream;
}

describe('useVoiceRecorder: stop while the microphone opens', () => {
  it('closes the microphone once it opens, records nothing, and reports it', async () => {
    const onError = vi.fn();
    const onTranscript = vi.fn();
    const { result } = renderHook(() => useVoiceRecorder({ onTranscript, onError }));
    let started: Promise<void> = Promise.resolve();
    act(() => { started = result.current.startRecording() as unknown as Promise<void>; });
    await act(async () => { await result.current.stopRecording(); });   // released: no recorder yet
    await act(async () => { resolveMic(stream()); await started; });
    expect(FakeRecorder.started).toBe(0);
    expect(trackStop).toHaveBeenCalled();
    expect(onError).toHaveBeenCalledWith(expect.stringContaining('too short'));
    expect(onTranscript).not.toHaveBeenCalled();
    expect(result.current.voiceState).toBe('idle');
  });

  it('a start after that records normally', async () => {
    const { result } = renderHook(() => useVoiceRecorder({ onTranscript: vi.fn(), onError: vi.fn() }));
    let started: Promise<void> = Promise.resolve();
    act(() => { started = result.current.startRecording() as unknown as Promise<void>; });
    await act(async () => { await result.current.stopRecording(); });
    await act(async () => { resolveMic(stream()); await started; });
    act(() => { started = result.current.startRecording() as unknown as Promise<void>; });
    await act(async () => { resolveMic(stream()); await started; });
    expect(FakeRecorder.started).toBe(1);
    expect(result.current.voiceState).toBe('recording');
  });

  it('two taps while the microphone opens: one stream, closed when it opens, nothing recorded', async () => {
    const onError = vi.fn();
    const { result } = renderHook(() => useVoiceRecorder({ onTranscript: vi.fn(), onError }));
    let started: Promise<void> = Promise.resolve();
    act(() => { started = result.current.startRecording() as unknown as Promise<void>; });
    await act(async () => { await result.current.stopRecording(); });
    act(() => { void result.current.startRecording(); });            // press 2 while the prompt is up
    await act(async () => { await result.current.stopRecording(); }); // release 2
    await act(async () => { resolveMic(stream()); await started; });
    expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalledTimes(1);
    expect(FakeRecorder.started).toBe(0);
    expect(trackStop).toHaveBeenCalled();
    expect(onError).toHaveBeenCalledTimes(1);
    expect(result.current.voiceState).toBe('idle');
  });

  it('a second press still held when the microphone opens records, and its release stops it', async () => {
    const { result } = renderHook(() => useVoiceRecorder({ onTranscript: vi.fn(), onError: vi.fn(), minDurationMs: 0 }));
    let started: Promise<void> = Promise.resolve();
    act(() => { started = result.current.startRecording() as unknown as Promise<void>; });
    await act(async () => { await result.current.stopRecording(); });
    act(() => { void result.current.startRecording(); });            // press 2, still held
    await act(async () => { resolveMic(stream()); await started; });
    expect(FakeRecorder.started).toBe(1);
    expect(result.current.voiceState).toBe('recording');
    await act(async () => { await result.current.stopRecording(); });
    expect(trackStop).toHaveBeenCalled();
  });
});
