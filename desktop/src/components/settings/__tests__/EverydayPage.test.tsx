/**
 * EverydayPage (Settings, Everyday): every change is saved when it is made, there is no save
 * button, and what cannot be saved keeps its old value. The shortcuts are stored only when the
 * system took them; the folder of the working copies waits until the one in use was read.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import EverydayPage from '../everyday/EverydayPage';
import i18n from '../../../i18n';
import { ApiError } from '../../../services/api';
import { SHORTCUTS_CHANGED_EVENT, type ShortcutsChangedDetail } from '../../../voice/VoiceEntry';
import { settingsConfig, show } from './harness';

const m = vi.hoisted(() => ({ folder: vi.fn(), get: vi.fn(), put: vi.fn(), status: vi.fn(), base: vi.fn(), theme: vi.fn(), accent: vi.fn(), desktop: { on: true } }));
vi.mock('../../../services/settings', () => ({ settingsService: { getAPIConfiguration: () => m.get(), updateAPIConfiguration: (u: unknown) => m.put(u) } }));
vi.mock('../../../services/worktreeBase', () => ({ worktreeBaseService: { status: () => m.status(), save: (v: string) => m.base(v) } }));
vi.mock('../../../services/tauri', async (real) => ({ ...(await real<object>()), isDesktop: () => m.desktop.on }));
vi.mock('@tauri-apps/plugin-dialog', () => ({ open: (o: unknown) => m.folder(o) }));
vi.mock('../../../contexts/ThemeContext', () => ({
  useTheme: () => ({ theme: 'dark', setTheme: m.theme, accentColor: 'blue', setAccentColor: m.accent }),
  ACCENT_PRESETS: [{ id: 'blue', labelKey: 'ui.ThemeContext.blue', color: 'blue' }, { id: 'rose', labelKey: 'ui.ThemeContext.rose', color: 'pink' }],
}));

const base = { configured: '~/SwarmAI', effective: '/home/u/.swarm-ai', runRoot: '', sessionRoot: '', active: false, problem: null, pending: [] as string[] };
const input = (id: string) => screen.getByTestId(id) as HTMLInputElement;
const enter = async (id: string, value: string) => {
  await waitFor(() => expect(input(id).disabled).toBe(false));
  fireEvent.change(input(id), { target: { value } });
  fireEvent.keyDown(input(id), { key: 'Enter' });
};
const said = (id: string) => screen.getByTestId(`${id}-saved`).textContent;
const asked: ShortcutsChangedDetail[] = [];
let answer: string | null = null;
const voice = (e: Event) => { const d = (e as CustomEvent<ShortcutsChangedDetail>).detail; asked.push(d); d.done?.(answer); };

beforeEach(() => {
  for (const f of [m.folder, m.get, m.put, m.status, m.base, m.theme, m.accent]) f.mockReset();
  m.get.mockResolvedValue(settingsConfig());
  m.put.mockImplementation(async (u: object) => settingsConfig(u as Record<string, unknown>));
  m.status.mockResolvedValue({ ...base });
  m.desktop.on = true;
  asked.length = 0;
  answer = null;
  window.addEventListener(SHORTCUTS_CHANGED_EVENT, voice);
});
afterEach(async () => { window.removeEventListener(SHORTCUTS_CHANGED_EVENT, voice); await i18n.changeLanguage('en'); localStorage.clear(); });

describe('EverydayPage', () => {
  it('has no save button; language, theme and accent change at the click, and the language is kept', async () => {
    show(<EverydayPage />);
    await waitFor(() => expect(input('repos-dir-field').value).toBe('~/SwarmAI-Repos'));
    expect(screen.queryByRole('button', { name: /^Save/ })).toBeNull();
    fireEvent.click(screen.getByTestId('theme-light'));
    expect(m.theme).toHaveBeenCalledWith('light');
    fireEvent.click(screen.getByRole('button', { name: 'Rose' }));
    expect(m.accent).toHaveBeenCalledWith('rose');
    // which accent is on is seen by its check, not only by its colour
    expect(screen.getByRole('button', { name: 'Blue' }).textContent).toBe('check');
    expect(screen.getByRole('button', { name: 'Rose' }).textContent).toBe('');
    fireEvent.click(screen.getByTestId('language-zh'));
    await waitFor(() => expect(screen.getByTestId('place-title').textContent).toBe('常用'));
    expect(localStorage.getItem('language')).toBe('zh');
  });

  it('notifications are the desktop app\'s, not the web UI\'s', () => {
    show(<EverydayPage />);
    expect(screen.getByRole('switch', { name: 'Call you with system notifications' })).toBeTruthy();
    m.desktop.on = false;
    show(<EverydayPage />);
    expect(screen.getAllByRole('switch', { name: 'Call you with system notifications' })).toHaveLength(1);
  });

  it('the folder of repositories: the trimmed one is sent, an empty one shows the default that comes back', async () => {
    show(<EverydayPage />);
    await enter('repos-dir-field', '  ~/Desktop/Work ');
    await waitFor(() => expect(m.put).toHaveBeenCalledWith({ reposDir: '~/Desktop/Work' }));
    await waitFor(() => expect(said('repos-dir')).toBe('Saved'));
    m.put.mockResolvedValueOnce(settingsConfig({ reposDir: '~/SwarmAI-Repos' }));
    await enter('repos-dir-field', '');
    await waitFor(() => expect(m.put).toHaveBeenLastCalledWith({ reposDir: '' }));
    await waitFor(() => expect(input('repos-dir-field').value).toBe('~/SwarmAI-Repos'));
  });

  it('settings that cannot be read: said, with a way to try again, and the fields wait', async () => {
    m.get.mockRejectedValueOnce(new Error('down'));
    show(<EverydayPage />);
    fireEvent.click(await screen.findByTestId('config-failed-retry'));
    await waitFor(() => expect(input('repos-dir-field').value).toBe('~/SwarmAI-Repos'));
    expect(screen.queryByTestId('config-failed')).toBeNull();
  });
});

describe('choosing a folder', () => {
  const choose = async (id: string) => {
    await waitFor(() => expect((screen.getByTestId(`${id}-choose`) as HTMLButtonElement).disabled).toBe(false));
    fireEvent.click(screen.getByTestId(`${id}-choose`));
  };

  it('the one chosen is saved like a typed one; none chosen writes nothing', async () => {
    m.get.mockResolvedValue(settingsConfig({ reposDir: '/u/repos' }));
    show(<EverydayPage />);
    m.folder.mockResolvedValueOnce(null).mockResolvedValueOnce('/u/work');
    await choose('repos-dir');
    await waitFor(() => expect(m.folder).toHaveBeenCalledTimes(1));
    expect(m.put).not.toHaveBeenCalled();
    await choose('repos-dir');
    await waitFor(() => expect(m.put).toHaveBeenCalledWith({ reposDir: '/u/work' }));
    expect(m.folder).toHaveBeenLastCalledWith(expect.objectContaining({ directory: true, multiple: false, defaultPath: '/u/repos' }));
    await waitFor(() => expect(said('repos-dir')).toBe('Saved'));
  });

  it('the old one, chosen while a typed one is still being saved, is the one that stays', async () => {
    let stored = '/u/repos';
    let first = () => {};
    m.get.mockResolvedValue(settingsConfig({ reposDir: stored }));
    m.put.mockImplementationOnce((u: { reposDir: string }) => new Promise((r) => { first = () => { stored = u.reposDir; r(settingsConfig({ reposDir: stored })); }; }))
      .mockImplementation(async (u: { reposDir: string }) => { stored = u.reposDir; return settingsConfig({ reposDir: stored }); });
    m.folder.mockResolvedValue('/u/repos');
    show(<EverydayPage />);
    await waitFor(() => expect(input('repos-dir-field').disabled).toBe(false));
    fireEvent.change(input('repos-dir-field'), { target: { value: '/u/work' } });
    fireEvent.blur(input('repos-dir-field'));   // the click on the button takes the field's focus
    await choose('repos-dir');
    await waitFor(() => expect(m.folder).toHaveBeenCalled());
    first();
    await waitFor(() => expect(m.put).toHaveBeenLastCalledWith({ reposDir: '/u/repos' }));
    await waitFor(() => expect(input('repos-dir-field').value).toBe('/u/repos'));
    expect(stored).toBe('/u/repos');
  });

  it('one that is refused says why, with the old one back', async () => {
    m.base.mockRejectedValue(new ApiError({ code: 'x', message: 'worktree_base: hidden folder' }, 422));
    m.folder.mockResolvedValue('/u/.hidden');
    show(<EverydayPage />);
    await choose('worktree-base');
    await waitFor(() => expect(said('worktree-base')).toBe('Not saved: hidden folder'));
    expect(m.base).toHaveBeenCalledWith('/u/.hidden');
    expect(input('worktree-base-field').value).toBe('~/SwarmAI');
  });

  it('a chooser that does not open says why, and a path can still be typed', async () => {
    m.folder.mockRejectedValue('no dialog');   // as the shell rejects: a plain text
    show(<EverydayPage />);
    await choose('repos-dir');
    await waitFor(() => expect(said('repos-dir')).toBe('Not saved: no dialog'));
    await enter('repos-dir-field', '~/Typed');
    await waitFor(() => expect(m.put).toHaveBeenCalledWith({ reposDir: '~/Typed' }));
  });

  it('the web UI has no folder chooser: the path is typed', async () => {
    m.desktop.on = false;
    show(<EverydayPage />);
    await waitFor(() => expect(input('repos-dir-field').disabled).toBe(false));
    expect(screen.queryByTestId('repos-dir-choose')).toBeNull();
    expect(screen.queryByTestId('worktree-base-choose')).toBeNull();
  });
});

describe('the voice entry', () => {
  it('a new shortcut is registered with the other one, then stored', async () => {
    show(<EverydayPage />);
    await enter('voice-ptt-field', ' Alt+Shift+K ');
    await waitFor(() => expect(said('voice-ptt')).toBe('Saved'));
    expect(asked[0]).toMatchObject({ ptt: 'Alt+Shift+K', stop: 'Alt+Shift+Escape' });
    expect(m.put).toHaveBeenCalledWith({ voicePttShortcut: 'Alt+Shift+K', voiceStopShortcut: 'Alt+Shift+Escape' });
  });

  it('one the system refuses is not stored, says why, and the old one is back', async () => {
    answer = 'taken by another app';
    show(<EverydayPage />);
    await enter('voice-stop-field', 'Alt+X');
    await waitFor(() => expect(said('voice-stop')).toContain('taken by another app'));
    expect(input('voice-stop-field').value).toBe('Alt+Shift+Escape');
    expect(m.put).not.toHaveBeenCalled();
  });

  it('one the backend refuses gives the voice entry back the ones it held', async () => {
    m.put.mockRejectedValue(new ApiError({ code: 'x', message: 'not a shortcut' }, 422));
    show(<EverydayPage />);
    await enter('voice-ptt-field', 'Alt+Q');
    await waitFor(() => expect(said('voice-ptt')).toContain('not a shortcut'));
    expect(asked.map((d) => d.ptt)).toEqual(['Alt+Q', 'Alt+Shift+Space']);
  });

  it('the keys of the other one are refused in words, before anything is asked', async () => {
    show(<EverydayPage />);
    await enter('voice-ptt-field', 'alt+shift+escape');
    await waitFor(() => expect(said('voice-ptt')).toContain('these keys stop it already'));
    expect(asked).toEqual([]);
    expect(m.put).not.toHaveBeenCalled();
  });

  it('two changed one after the other keep both', async () => {
    show(<EverydayPage />);
    await enter('voice-ptt-field', 'Alt+K');
    await enter('voice-stop-field', 'Alt+L');
    await waitFor(() => expect(m.put).toHaveBeenLastCalledWith({ voicePttShortcut: 'Alt+K', voiceStopShortcut: 'Alt+L' }));
  });

  it('who turns speech into text is saved at the click; the web UI has no shortcuts', async () => {
    m.desktop.on = false;
    show(<EverydayPage />);
    await waitFor(() => expect(screen.getByTestId('voice-engine-pick-transcribe').getAttribute('aria-pressed')).toBe('true'));
    fireEvent.click(screen.getByTestId('voice-engine-pick-sensevoice'));
    await waitFor(() => expect(m.put).toHaveBeenCalledWith({ voiceSttEngine: 'sensevoice' }));
    expect(screen.queryByTestId('voice-ptt')).toBeNull();
  });
});

describe('the folder of the working copies', () => {
  const status = () => screen.getByTestId('worktree-base-status').textContent;

  it('says which is in use and what keeps the old one in use', async () => {
    m.status.mockResolvedValue({ ...base, pending: ['/home/u/.swarm-ai/worktrees/run_a'] });
    show(<EverydayPage />);
    await waitFor(() => expect(status()).toContain('In use now: /home/u/.swarm-ai'));
    expect(status()).toContain('/home/u/.swarm-ai/worktrees/run_a');
    expect(input('worktree-base-field').value).toBe('~/SwarmAI');
  });

  it('says why a folder is not used, and why a new one was refused', async () => {
    m.status.mockResolvedValue({ ...base, configured: '/data/x', problem: '/data/x does not exist' });
    m.base.mockRejectedValue(new ApiError({ code: 'x', message: 'worktree_base: hidden folder' }, 422));
    show(<EverydayPage />);
    await waitFor(() => expect(status()).toContain('The folder you set is not used: /data/x does not exist'));
    await enter('worktree-base-field', '  ~/.hidden ');
    await waitFor(() => expect(said('worktree-base')).toBe('Not saved: hidden folder'));
    expect(m.base).toHaveBeenCalledWith('~/.hidden');
    expect(input('worktree-base-field').value).toBe('/data/x');
  });

  it('waits until the folder in use was read, and offers to read it again', async () => {
    m.status.mockRejectedValueOnce(new Error('offline'));
    show(<EverydayPage />);
    const retry = await screen.findByTestId('worktree-base-failed-retry');
    expect(input('worktree-base-field').disabled).toBe(true);
    fireEvent.click(retry);
    await waitFor(() => expect(input('worktree-base-field').disabled).toBe(false));
  });

  it('a save says it counts from the next start, also when the folder in use cannot be read then', async () => {
    m.status.mockResolvedValueOnce({ ...base }).mockRejectedValue(new Error('offline'));
    m.base.mockResolvedValue(undefined);
    show(<EverydayPage />);
    await enter('worktree-base-field', '~/Work');
    await waitFor(() => expect(said('worktree-base')).toBe('Saved. It counts from the next start of SwarmAI'));
  });
});
