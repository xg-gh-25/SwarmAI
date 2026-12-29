/**
 * UpdateNotification: a restart into the downloaded update that fails is said in the pop-up,
 * and can be tried again from there.
 */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import '../../../i18n';

const m = vi.hoisted(() => ({ restart: vi.fn() }));
vi.mock('../../../services/updater', () => ({
  checkForUpdates: async () => ({ version: '2.11.0' }), downloadAndInstallUpdate: async () => undefined,
  restartApp: () => m.restart(), getUpdateInfo: () => ({ version: '2.11.0' }), formatBytes: String,
}));

import UpdateNotification from '../UpdateNotification';

beforeEach(() => { vi.useFakeTimers(); vi.spyOn(console, 'error').mockImplementation(() => {}); });
afterEach(() => { cleanup(); vi.useRealTimers(); vi.restoreAllMocks(); });

it('a restart that fails is said, and can be tried again', async () => {
  render(<UpdateNotification />);
  await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Update Now/ })); });
  expect(screen.queryByRole('alert')).toBeNull();
  m.restart.mockRejectedValueOnce('relaunch refused');          // Tauri rejects with a string
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Restart Now/ })); });
  expect(screen.getByRole('alert').textContent).toContain('The app did not restart.');
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: /Restart Now/ })); });
  expect(m.restart).toHaveBeenCalledTimes(2);
  expect(screen.queryByRole('alert')).toBeNull();
});
