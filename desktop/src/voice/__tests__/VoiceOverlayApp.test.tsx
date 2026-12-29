/**
 * The overlay window renders what the main window sends and asks for Stop through the shell.
 */
import { act, fireEvent, render, screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { INITIAL_OVERLAY_STATE, type VoiceOverlayState } from '../overlayState';

const handlers: Record<string, (e: { payload: unknown }) => void> = {};
const invoke = vi.fn(async () => 200);
const emitTo = vi.fn(async () => {});
vi.mock('@tauri-apps/api/core', () => ({ invoke: (...a: unknown[]) => invoke(...(a as [])) }));
vi.mock('@tauri-apps/api/event', () => ({
  listen: vi.fn(async (name: string, cb: (e: { payload: unknown }) => void) => { handlers[name] = cb; return () => {}; }),
  emitTo: (...a: unknown[]) => emitTo(...(a as [])),
}));

import VoiceOverlayApp from '../VoiceOverlayApp';

const push = (s: Partial<VoiceOverlayState>) => act(() => handlers['voice-overlay-state']({ payload: { ...INITIAL_OVERLAY_STATE, ...s } }));

describe('VoiceOverlayApp', () => {
  beforeEach(() => { invoke.mockClear(); emitTo.mockClear(); });

  it('asks the main window for the state, then shows operating <app> with Stop', async () => {
    render(<VoiceOverlayApp />);
    await act(async () => {});
    expect(emitTo).toHaveBeenCalledWith('main', 'voice-overlay-ready', {});
    push({ phase: 'working', transcript: '在 Notes 里新建一条', lease: { app: 'Notes', sessionId: 'v' } });
    expect(screen.getByTestId('voice-overlay-status').textContent).toContain('Notes');
    expect(screen.getByTestId('voice-overlay-detail').textContent).toBe('在 Notes 里新建一条');
    fireEvent.click(screen.getByTestId('voice-overlay-stop'));
    expect(invoke).toHaveBeenCalledWith('computer_stop');
    expect(emitTo).toHaveBeenCalledWith('main', 'voice-overlay-stop', {});
  });

  it('says that the stop shortcut does not work, only while there is something to stop', async () => {
    render(<VoiceOverlayApp />);
    await act(async () => {});
    push({ lease: { app: 'Notes', sessionId: 'v' } });
    expect(screen.queryByTestId('voice-overlay-stop-key')).toBeNull();
    push({ lease: { app: 'Notes', sessionId: 'v' }, stopKeyRefused: 'Alt+Shift+Escape' });
    expect(screen.getByTestId('voice-overlay-stop-key').textContent).toContain('Alt+Shift+Escape');
    push({ phase: 'done', stopKeyRefused: 'Alt+Shift+Escape' });
    expect(screen.queryByTestId('voice-overlay-stop-key')).toBeNull();
  });

  it('no Stop without a lease; an i18n key as the error is translated', async () => {
    render(<VoiceOverlayApp />);
    await act(async () => {});
    push({ phase: 'error', error: 'voice.overlay.noSpeech' });
    expect(screen.queryByTestId('voice-overlay-stop')).toBeNull();
    expect(screen.getByTestId('voice-overlay-detail').textContent).not.toBe('voice.overlay.noSpeech');
  });
});
