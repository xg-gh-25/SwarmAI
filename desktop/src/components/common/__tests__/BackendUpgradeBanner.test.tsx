/**
 * The app-older notice (desktop/src-tauri/src/lib.rs `note_backend_newer`): an app older
 * than its backend keeps that backend and says so.
 *
 * Questions answered:
 * - a notice raised before the banner mounted (the cold-start decision runs before the
 *   frontend listens) is read from the `backend_newer_than_app` command and shown;
 * - one raised later arrives as the `backend-newer-than-app` event;
 * - it names both versions, stays (no auto-hide) and goes only when dismissed;
 * - with nothing to report the banner renders nothing.
 */
import { render, screen, act, fireEvent } from '@testing-library/react';
import { describe, it, expect, vi, beforeEach } from 'vitest';

const handlers: Record<string, (e: { payload: unknown }) => void> = {};
const invokeMock = vi.fn();

vi.mock('../../../services/tauri', () => ({ isDesktop: () => true }));
vi.mock('@tauri-apps/api/event', () => ({
  listen: vi.fn(async (name: string, cb: (e: { payload: unknown }) => void) => {
    handlers[name] = cb;
    return () => { delete handlers[name]; };
  }),
}));
vi.mock('@tauri-apps/api/core', () => ({ invoke: (...a: unknown[]) => invokeMock(...a) }));
vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    t: (key: string, opts?: Record<string, unknown>) =>
      opts ? `${key} ${Object.entries(opts).map(([k, v]) => `${k}=${v}`).join(' ')}` : key,
  }),
}));

import BackendUpgradeBanner from '../BackendUpgradeBanner';

const flush = async () => { await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };

describe('BackendUpgradeBanner app-older notice', () => {
  beforeEach(() => {
    for (const k of Object.keys(handlers)) delete handlers[k];
    invokeMock.mockReset();
  });

  it('shows the app-older notice raised before mount', async () => {
    invokeMock.mockResolvedValue({ app: '2.7.0', backend: '2.8.0' });
    // fake timers from the start, so a timer set at mount is one the test can run out
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      render(<BackendUpgradeBanner />);
      await flush();
      expect(invokeMock).toHaveBeenCalledWith('backend_newer_than_app');
      const notice = screen.getByTestId('app-older-notice');
      expect(notice.textContent).toContain('ui.BackendUpgradeBanner.appOlder');
      expect(notice.textContent).toContain('app=2.7.0');
      expect(notice.textContent).toContain('backend=2.8.0');
      // it stays: the banner's other states auto-hide after 4s / 8s, this one does not
      await act(async () => { await vi.advanceTimersByTimeAsync(60_000); });
      expect(screen.queryByTestId('app-older-notice')).not.toBeNull();
      fireEvent.click(screen.getByText('ui.BackendUpgradeBanner.dismiss'));
      expect(screen.queryByTestId('app-older-notice')).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it('shows the notice raised by the event after mount', async () => {
    invokeMock.mockResolvedValue(null);
    const { container } = render(<BackendUpgradeBanner />);
    await flush();
    expect(container.textContent).toBe('');
    await act(async () => {
      handlers['backend-newer-than-app']({ payload: { app: '2.7.0', backend: '2.9.1' } });
    });
    expect(screen.getByTestId('app-older-notice').textContent).toContain('backend=2.9.1');
  });

  it('removes every listener when it unmounts before they are registered', async () => {
    invokeMock.mockResolvedValue(null);
    const { unmount } = render(<BackendUpgradeBanner />);
    unmount();
    await flush();
    expect(Object.keys(handlers)).toEqual([]);
  });

  it('renders nothing when the command is missing and no event comes', async () => {
    invokeMock.mockRejectedValue(new Error('unknown command'));
    const { container } = render(<BackendUpgradeBanner />);
    await flush();
    expect(container.textContent).toBe('');
  });
});
