/**
 * Settings → Voice entry: the engine and the shortcuts are saved through PUT /settings, then the
 * voice entry re-registers the shortcuts and the section says whether the system took them.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import VoiceEntrySection from '../VoiceEntrySection';
import { SHORTCUTS_CHANGED_EVENT, type ShortcutsChangedDetail } from '../../../voice/VoiceEntry';

const mockGet = vi.fn();
const mockUpdate = vi.fn();
vi.mock('../../../services/settings', () => ({
  settingsService: {
    getAPIConfiguration: (...a: unknown[]) => mockGet(...a),
    updateAPIConfiguration: (...a: unknown[]) => mockUpdate(...a),
  },
}));
vi.mock('../../../services/tauri', () => ({ isDesktop: () => true, getApiBaseUrl: () => 'http://localhost:18321' }));

describe('VoiceEntrySection', () => {
  beforeEach(() => {
    mockGet.mockReset().mockResolvedValue({ voiceSttEngine: 'sensevoice', voicePttShortcut: 'Alt+Shift+Space', voiceStopShortcut: 'Alt+Shift+Escape' });
    mockUpdate.mockReset().mockResolvedValue({});
  });

  it('shows the stored values and saves the edited ones, then re-registers', async () => {
    const seen: ShortcutsChangedDetail[] = [];
    const onChange = (e: Event) => { const d = (e as CustomEvent<ShortcutsChangedDetail>).detail; seen.push(d); d.done?.(null); };
    window.addEventListener(SHORTCUTS_CHANGED_EVENT, onChange);
    render(<VoiceEntrySection />);
    const engine = await screen.findByLabelText('Transcription engine');
    await waitFor(() => expect((engine as HTMLSelectElement).value).toBe('sensevoice'));
    fireEvent.change(engine, { target: { value: 'transcribe' } });
    fireEvent.change(screen.getByLabelText('Push to talk'), { target: { value: ' Alt+Shift+K ' } });
    fireEvent.click(screen.getByText('Save'));
    await waitFor(() => expect(screen.getByTestId('voice-entry-status').textContent).toBe('Saved'));
    expect(mockUpdate).toHaveBeenCalledWith({ voiceSttEngine: 'transcribe', voicePttShortcut: 'Alt+Shift+K', voiceStopShortcut: 'Alt+Shift+Escape' });
    expect(seen[0]).toMatchObject({ ptt: 'Alt+Shift+K', stop: 'Alt+Shift+Escape' });
    window.removeEventListener(SHORTCUTS_CHANGED_EVENT, onChange);
  });

  it('a shortcut the system refuses is not saved', async () => {
    const onChange = (e: Event) => (e as CustomEvent<ShortcutsChangedDetail>).detail.done?.('taken by another app');
    window.addEventListener(SHORTCUTS_CHANGED_EVENT, onChange);
    render(<VoiceEntrySection />);
    await screen.findByLabelText('Transcription engine');
    fireEvent.click(screen.getByText('Save'));
    await waitFor(() => expect(screen.getByTestId('voice-entry-status').textContent).toContain('taken by another app'));
    expect(screen.getByTestId('voice-entry-status').textContent).toContain('Not saved');
    expect(mockUpdate).not.toHaveBeenCalled();
    window.removeEventListener(SHORTCUTS_CHANGED_EVENT, onChange);
  });

  it('a backend refusal puts the held shortcuts back', async () => {
    const seen: ShortcutsChangedDetail[] = [];
    const onChange = (e: Event) => { const d = (e as CustomEvent<ShortcutsChangedDetail>).detail; seen.push(d); d.done?.(null); };
    window.addEventListener(SHORTCUTS_CHANGED_EVENT, onChange);
    mockUpdate.mockRejectedValue({ response: { data: { detail: 'the push-to-talk and stop shortcuts must differ' } } });
    render(<VoiceEntrySection />);
    await screen.findByLabelText('Transcription engine');
    await waitFor(() => expect((screen.getByLabelText('Push to talk') as HTMLInputElement).value).toBe('Alt+Shift+Space'));
    fireEvent.change(screen.getByLabelText('Push to talk'), { target: { value: 'Alt+Shift+Escape' } });
    fireEvent.click(screen.getByText('Save'));
    await waitFor(() => expect(screen.getByTestId('voice-entry-status').textContent).toContain('must differ'));
    expect(seen.map((d) => d.ptt)).toEqual(['Alt+Shift+Escape', 'Alt+Shift+Space']);
    window.removeEventListener(SHORTCUTS_CHANGED_EVENT, onChange);
  });
});
