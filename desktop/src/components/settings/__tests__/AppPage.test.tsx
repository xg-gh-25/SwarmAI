/**
 * AppPage (Settings, This app): is the first line true (the service, the hourly backup, a newer
 * version); does the update flow go through its steps; is the data's real folder shown; does
 * the setup start again; does the copy on GitHub do what its page did?
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import AppPage from '../app/AppPage';
import type { StoreBackup } from '../../../services/storeBackup';
import { show } from './harness';

// the installed app, not a dev build: it has a version, updates and tools to check
const m = vi.hoisted(() => { vi.stubEnv('DEV', false); return {
  service: vi.fn(), backup: vi.fn(), status: vi.fn(), reset: vi.fn(), github: vi.fn(), run: vi.fn(), config: vi.fn(), restore: vi.fn(),
  check: vi.fn(), get: vi.fn(), restart: vi.fn(), found: { now: undefined as { update: { version: string } | null } | undefined, install: undefined as object | undefined, heard: new Set<() => void>(), tell() { this.heard.forEach((f) => f()); } },
}; });
vi.mock('../../../services/tauri', async (real) => ({ ...(await real<object>()), isDesktop: () => true,
  tauriService: { getBackendStatus: () => m.service(), checkNodejsVersion: async () => 'v22', checkPythonVersion: async () => { throw new Error('none'); } } }));
vi.mock('@tauri-apps/api/app', () => ({ getVersion: async () => '2.10.1' }));
vi.mock('../../../services/storeBackup', async (real) => ({ ...(await real<object>()), storeBackupService: { overview: () => m.backup(), files: vi.fn(), restore: vi.fn() } }));
vi.mock('../../../services/system', async (real) => ({ ...(await real<object>()), systemService: {
  getStatus: () => m.status(), resetOnboarding: () => m.reset(), getBackupStatus: () => m.github(), runBackup: () => m.run(), updateBackupConfig: (c: unknown) => m.config(c), restoreBackup: (...a: unknown[]) => m.restore(...a) } }));
vi.mock('../../../services/updater', () => ({
  checkForUpdates: () => m.check(), downloadAndInstallUpdate: (...a: unknown[]) => m.get(...a), restartApp: () => m.restart(), formatBytes: (n: number) => `${n} B`,
  lastUpdateCheck: () => m.found.now, currentInstall: () => m.found.install, onUpdateChange: (f: () => void) => { m.found.heard.add(f); return () => { m.found.heard.delete(f); }; },
}));

const kept = (over: Partial<StoreBackup> = {}): StoreBackup => ({ enabled: true, last_at: '2026-12-28T10:00:00+00:00', last_error: null, count: 1,
  oldest_at: '2026-12-28T10:00:00+00:00', path: '/data/backups/stores', snapshots: [{ name: '20261228T100000Z', at: '2026-12-28T10:00:00+00:00' }], databases: [], used_bytes: null, not_covered: [], going_back: null, ...over });
const title = () => screen.getByTestId('place-title').textContent;
const sub = () => screen.getByTestId('place-title').nextElementSibling?.textContent;
/** how far the install is, as services/updater tells it (its own test: services/__tests__/updater) */
const install = (now: object) => { m.found.install = now; act(() => m.found.tell()); };
const find = (update: { version: string } | null) => { m.found.now = { update }; act(() => m.found.tell()); };

beforeEach(() => {
  for (const f of Object.values(m)) if (typeof f === 'function') f.mockReset();
  m.found.now = undefined;
  m.found.install = undefined;
  m.service.mockResolvedValue({ running: true, port: 18321, is_daemon_mode: true });
  m.backup.mockResolvedValue(kept());
  m.status.mockResolvedValue({ dataDir: '/data/swarm' });
  m.github.mockResolvedValue({ lastBackup: null, repoUrl: 'https://github.com/a/b.git', enabled: true });
});

describe('the first line', () => {
  it('all is well once the service was seen running; the newest is said only after a look', async () => {
    show(<AppPage />);
    expect(title()).toBe('Looking…');
    await waitFor(() => expect(title()).toBe('All is well'));
    await waitFor(() => expect(sub()).toBe('SwarmAI 2.10.1'));
    find(null);
    expect(sub()).toBe('SwarmAI 2.10.1, the newest');
    expect(screen.getByTestId('app-version-name').textContent).toBe('SwarmAI 2.10.1');
  });

  it.each([
    ['the service', () => m.service.mockResolvedValue({ running: false, port: 1, is_daemon_mode: false }), 'The background service is not running'],
    ['the hourly backup', () => m.backup.mockResolvedValue(kept({ last_error: 'low_disk' })), 'The last backup was not made'],
    ['the backup of the chats', () => m.backup.mockResolvedValue(kept({ databases: [{ store: 'data.db', last_at: null, last_error: 'failed', count: 0, oldest_at: null, copies: [] }] })), 'The last backup was not made'],
    ['the backup cannot be read', () => m.backup.mockRejectedValue(new Error('down')), 'The backups could not be read'],
    ['no backup is made', () => m.backup.mockResolvedValue(kept({ enabled: false })), 'No backup is being made'],
    ['a newer version', () => { m.found.now = { update: { version: '2.11.0' } }; }, 'Version 2.11.0 is out'],
    ['one that is installed', () => { m.found.now = { update: { version: '2.11.0' } }; m.found.install = { phase: 'ready' }; }, 'A restart finishes the update'],
  ])('says what is not: %s', async (_what, set, said) => {
    set();
    show(<AppPage />);
    await waitFor(() => expect(title()).toBe(said));
  });
});

it('is not called well while the backup is still being read', async () => {
  m.backup.mockReturnValue(new Promise(() => {}));
  show(<AppPage />);
  await waitFor(() => expect(screen.getByTestId('app-service').textContent).toContain('Port'));
  expect(title()).toBe('Looking…');
});

describe('an update', () => {
  it('is looked for, downloaded with its progress, and restarted into', async () => {
    m.check.mockImplementation(async () => { m.found.now = { update: { version: '2.11.0' } }; m.found.tell(); return m.found.now.update; });
    m.get.mockResolvedValue(undefined);
    show(<AppPage />);
    fireEvent.click(screen.getByTestId('update-check'));
    fireEvent.click(await screen.findByTestId('update-download'));
    install({ phase: 'downloading', progress: { downloaded: 50, total: 100, percentage: 50 } });
    expect(screen.getByRole('progressbar').getAttribute('aria-valuenow')).toBe('50');
    expect(m.get.mock.calls[0][0]).toEqual({ version: '2.11.0' });
    expect(screen.queryByTestId('update-download')).toBeNull();
    install({ phase: 'ready', progress: null });
    fireEvent.click(screen.getByTestId('update-restart'));
    expect(m.restart).toHaveBeenCalled();
  });

  it('a restart that fails is said, and can be tried again', async () => {
    m.found.now = { update: { version: '2.11.0' } };
    m.found.install = { phase: 'ready', progress: null };
    m.restart.mockRejectedValueOnce('relaunch refused');        // Tauri rejects with a string
    show(<AppPage />);
    fireEvent.click(screen.getByTestId('update-restart'));
    await waitFor(() => expect(screen.getByTestId('update-said').textContent).toBe('The app did not restart. Try again, or quit it and open it yourself.'));
    fireEvent.click(screen.getByTestId('update-restart'));
    await waitFor(() => expect(screen.getByTestId('update-said').textContent).toBe('Installed. It counts after a restart.'));
    expect(m.restart).toHaveBeenCalledTimes(2);
  });

  it('installed before this page was opened: a restart is offered, not another download', async () => {
    m.found.now = { update: { version: '2.11.0' } };
    m.found.install = { phase: 'ready', progress: null };
    show(<AppPage />);
    expect(screen.getByTestId('update-restart')).toBeTruthy();
    expect(screen.queryByTestId('update-download')).toBeNull();
  });

  it('one that did not install says why, and is looked for again', async () => {
    m.found.now = { update: { version: '2.11.0' } };
    m.found.install = { phase: 'failed', progress: null, error: new Error('no room') };
    show(<AppPage />);
    expect(screen.getByTestId('update-said').textContent).toBe('no room');
    m.check.mockRejectedValueOnce(new Error('offline'));
    fireEvent.click(screen.getByTestId('update-check'));
    await waitFor(() => expect(screen.getByTestId('update-said').textContent).toBe('offline'));
  });

  it('a look that failed says why, tries again, and calls nothing the newest', async () => {
    find(null);
    m.check.mockRejectedValueOnce(new Error('offline')).mockResolvedValue(null);
    show(<AppPage />);
    fireEvent.click(screen.getByTestId('update-check'));
    await waitFor(() => expect(screen.getByTestId('update-said').textContent).toBe('offline'));
    expect(screen.queryByText('SwarmAI 2.10.1, the newest')).toBeNull();
    fireEvent.click(screen.getByTestId('update-check'));
    await waitFor(() => expect(screen.getByTestId('update-said').textContent).toBe('This is the newest version.'));
  });
});

it('the real data folder, the logs in it, the service and the tools it needs', async () => {
  show(<AppPage />);
  await waitFor(() => expect(screen.getByTestId('about-data-dir').textContent).toBe('/data/swarm/'));
  expect(screen.getByTestId('app-logs').textContent).toContain('/data/swarm/logs/');
  await waitFor(() => expect(screen.getByTestId('app-service').textContent).toContain('Port 18321'));
  expect(screen.getByTestId('app-service').textContent).toContain('Runs with the window closed too');
  await waitFor(() => expect(screen.getByTestId('app-tools').textContent).toContain('Python is not installed'));
});

it('the setup again: forgets that it was done, then starts the app anew', async () => {
  const reload = vi.fn();
  vi.stubGlobal('location', { ...window.location, reload });
  m.reset.mockResolvedValue(undefined);
  show(<AppPage />);
  fireEvent.click(screen.getByTestId('app-setup-again'));
  await waitFor(() => expect(reload).toHaveBeenCalled());
  expect(m.reset).toHaveBeenCalled();
  vi.unstubAllGlobals();
});

it('the setup again: a service that does not answer is said', async () => {
  m.reset.mockRejectedValue(new Error('no answer'));
  show(<AppPage />);
  fireEvent.click(screen.getByTestId('app-setup-again'));
  expect((await screen.findByTestId('app-setup-failed')).textContent).toBe('It did not start: no answer');
});

describe('the copy on GitHub', () => {
  const said = () => screen.getByTestId('github-backup-said').textContent;

  it('backs up now and says how it went', async () => {
    m.run.mockResolvedValue({ status: 'x', tablesExported: 1, commit: null, pushStatus: 'refused', refuseReason: 'no_remote' });
    show(<AppPage />);
    fireEvent.click(await screen.findByTestId('github-backup-now'));
    await waitFor(() => expect(said()).toBe('Backup stopped: no backup repository is set. Set one up in Settings.'));
  });

  it('not set up: no backing up, and restoring asks for the repository first', async () => {
    m.github.mockResolvedValue({ lastBackup: null, repoUrl: null, enabled: true });
    m.config.mockResolvedValue(undefined);
    show(<AppPage />);
    fireEvent.click(await screen.findByTestId('github-restore-open'));
    expect(screen.queryByTestId('github-backup-now')).toBeNull();
    fireEvent.click(screen.getByTestId('github-restore-go'));
    expect(said()).toBe('Enter the address of the repository first.');
    expect(m.restore).not.toHaveBeenCalled();
    fireEvent.change(screen.getByTestId('github-backup-repo'), { target: { value: 'https://github.com/me/r.git' } });
    fireEvent.change(screen.getByTestId('github-backup-token'), { target: { value: 'tok' } });
    fireEvent.click(screen.getByTestId('github-backup-save'));
    await waitFor(() => expect(said()).toBe('Backup configuration saved.'));
    expect(document.activeElement).toBe(screen.getByTestId('github-restore-open'));
    expect(m.config).toHaveBeenCalledWith({ repoUrl: 'https://github.com/me/r.git', token: 'tok' });
  });

  it('a restore says each step, and stops at an error', async () => {
    m.restore.mockImplementation(async function* () { yield { stage: 'clone', progress: 20, detail: 'cloning' }; yield { stage: 'config', progress: 20, error: 'not a fresh install' }; yield { stage: 'never', progress: 30 }; });
    show(<AppPage />);
    fireEvent.click(await screen.findByTestId('github-restore-open'));
    fireEvent.click(screen.getByTestId('github-restore-go'));
    await waitFor(() => expect(said()).toBe('not a fresh install'));
    expect(m.restore).toHaveBeenCalledWith('https://github.com/a/b.git', undefined);
    expect(screen.getByTestId('github-restore').textContent).toContain('Getting the copy from GitHub');
    expect(screen.getByTestId('github-restore').textContent).not.toMatch(/clone|never/);
    expect(screen.getByTestId('github-restore-go')).toHaveAccessibleName('Retry Restore');
  });

  it('a restore that worked says so, and is not offered again as a retry', async () => {
    m.restore.mockImplementation(async function* () { yield { stage: 'verify', progress: 90 }; yield { stage: 'verify', progress: 100 }; });
    show(<AppPage />);
    fireEvent.click(await screen.findByTestId('github-restore-open'));
    fireEvent.click(screen.getByTestId('github-restore-go'));
    await waitFor(() => expect(said()).toBe('It is all back.'));
    expect(screen.getByTestId('github-restore-go')).toHaveAccessibleName('Restore from Backup');
  });

  it('Escape in its form closes the form, not the page, and the button that opened it has the focus', async () => {
    const page = vi.fn();
    window.addEventListener('keydown', page);
    show(<AppPage />);
    fireEvent.click(await screen.findByTestId('github-backup-setup'));
    const repo = screen.getByTestId('github-backup-repo');
    fireEvent.keyDown(repo, { key: 'Escape' });
    expect(screen.queryByTestId('github-backup-form')).toBeNull();
    expect(document.activeElement).toBe(screen.getByTestId('github-backup-setup'));
    expect((page.mock.calls[0][0] as KeyboardEvent).defaultPrevented).toBe(true);   // hooks/useLayer leaves such a key alone
    window.removeEventListener('keydown', page);
  });

  it('its state cannot be read: said, and tried again', async () => {
    m.github.mockRejectedValueOnce(new Error('down'));
    show(<AppPage />);
    fireEvent.click(await screen.findByTestId('github-backup-failed-retry'));
    expect(await screen.findByTestId('github-backup-now')).toBeTruthy();
  });
});
