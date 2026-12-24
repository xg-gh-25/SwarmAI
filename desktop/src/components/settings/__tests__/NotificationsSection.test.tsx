/**
 * Settings → General → System notifications: on by default and kept; when the system
 * refuses them it says so and where to allow them, for this system, and asks again when the
 * person comes back; the web UI has no such setting.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import '../../../i18n';

const { invoke, detectOs } = vi.hoisted(() => ({ invoke: vi.fn(), detectOs: vi.fn(() => 'mac') }));
vi.mock('@tauri-apps/api/core', () => ({ invoke }));
vi.mock('../../../utils/platform', async (real) => ({ ...(await real<object>()), detectOs }));

import { notificationsOn } from '../../../services/systemNotifications';
import NotificationsSection from '../NotificationsSection';

const shell = window as unknown as Record<string, unknown>;
const blocked = () => screen.queryByRole('status')?.textContent ?? '';

describe('NotificationsSection', () => {
  beforeEach(() => { shell.__TAURI_INTERNALS__ = {}; localStorage.clear(); invoke.mockReset(); invoke.mockResolvedValue('granted'); });
  afterEach(() => { delete shell.__TAURI_INTERNALS__; });

  it('is on until turned off, and stays off', async () => {
    const first = render(<NotificationsSection />);
    const toggle = screen.getByRole('switch', { name: 'System notifications' });
    expect(toggle.getAttribute('aria-checked')).toBe('true');
    fireEvent.click(toggle);
    expect(toggle.getAttribute('aria-checked')).toBe('false');
    expect(notificationsOn()).toBe(false);
    first.unmount();
    render(<NotificationsSection />);
    expect(screen.getByRole('switch').getAttribute('aria-checked')).toBe('false');
    await act(async () => {});
  });

  it.each([['mac', 'System Settings > Notifications > SwarmAI'], ['windows', 'Settings > System > Notifications']])(
    'refused by the system (%s): says so and where to allow it; not while the switch is off', async (os, where) => {
      detectOs.mockReturnValue(os); invoke.mockResolvedValue('denied');
      render(<NotificationsSection />);
      await waitFor(() => expect(blocked()).toContain(where));
      fireEvent.click(screen.getByRole('switch'));
      expect(blocked()).toBe('');
    });

  it('allowed meanwhile in the system settings: the line goes when the person comes back', async () => {
    invoke.mockResolvedValue('denied');
    render(<NotificationsSection />);
    await waitFor(() => expect(blocked()).not.toBe(''));
    invoke.mockResolvedValue('granted');
    fireEvent(window, new Event('focus'));
    await waitFor(() => expect(blocked()).toBe(''));
  });

  it.each(['prompt', 'unknown'])('%s is not refused', async (answer) => {
    invoke.mockResolvedValue(answer);
    render(<NotificationsSection />);
    await act(async () => {});
    expect(blocked()).toBe('');
  });

  it('the web UI has no such setting', () => {
    delete shell.__TAURI_INTERNALS__;
    const { container } = render(<NotificationsSection />);
    expect(container.innerHTML).toBe('');
    expect(invoke).not.toHaveBeenCalled();
  });
});
