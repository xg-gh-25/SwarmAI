/**
 * An SSH machine whose Hive finds no SSH certificate file (backend core/carriers/ssh
 * ``cert_missing``): it can clone no internal repository, so it takes no task that needs the
 * private network or names it, and general tasks still go there. And a certificate that ends
 * within a few hours, said with the time left so it is renewed before its tasks lose git.
 *
 * Questions: (1) is the row amber (attention, not error: it still takes work) with its own word,
 * and does it say right away what fixes it (the machine's renew command) with the button that
 * runs it; does opening it say why (the file, never the SSH agent); (2) is its header place amber
 * with the same word; (3) does a certificate ending in under three hours show the time left,
 * and one ending later nothing?
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent, within } from '@testing-library/react';

const mocks = { list: vi.fn() };
vi.mock('../../../services/hive', async (orig) => ({
  ...(await orig<typeof import('../../../services/hive')>()),
  hiveService: {
    listSsh: (...a: unknown[]) => mocks.list(...a), addSsh: vi.fn(), retrySsh: vi.fn(),
    setSshOptions: vi.fn(), removeSsh: vi.fn(), updateSsh: vi.fn(),
  },
}));
vi.mock('../../settings/HiveBrains', () => ({ HiveBrains: () => null }));
vi.mock('../../../services/tauri', () => ({ isDesktop: () => true }));
vi.mock('../../../services/awsAccount', () => ({ awsAccountService: { get: vi.fn(async () => ({ hive: null })) } }));

import { SshMachinesSection, forgetSettingsForTests, sshTone, timeLeft } from '../SwarmOutSettings';
import { FleetPills } from '../FleetPills';
import type { SshMachine } from '../../../services/hive';
import type { SwarmOutFleetHive } from '../../../services/swarmOut';
import i18n from '../../../i18n';

const now = Date.now() / 1000;
const base = {
  version: '2.7.0', instance_type: 'x86_64 · 4 vCPU · 15 GB', error_message: null, tunnel_error: '',
  cert_valid_until: now + 8 * 3600, free_gb: 40, restarts: 0, blocked: null, reachable: true, status: 'running',
  config: { ssh_host: 'dev-dsk.example.com', reaches_private: true, general_tasks: true, mounts: ['/workplace'],
    mounts_auto: true, cert_renew_hint: 'mwinit -o', identity: 'rolesanywhere', not_after: now + 20 * 86400, renew_error: null },
};
const MACHINES = [
  { ...base, id: 'm1', name: 'ok-box' },
  { ...base, id: 'm2', name: 'no-cert-box', blocked: 'cert_missing', cert_valid_until: null },
  { ...base, id: 'm3', name: 'soon-box', cert_valid_until: now + 2 * 3600 + 10 * 60 },
];

beforeEach(() => {
  forgetSettingsForTests();
  mocks.list.mockReset();
  mocks.list.mockResolvedValue(MACHINES);
});

const row = (name: string) => screen.getAllByTestId('so-ssh-row').find((r) => r.textContent?.includes(name))!;

describe('an SSH machine without a certificate file', () => {
  it('is amber with its own word, names the fix with its button, and says why when opened', async () => {
    render(<SshMachinesSection onError={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(3));
    expect(row('no-cert-box').dataset.tone).toBe('attention');
    expect(row('no-cert-box').textContent).toContain(i18n.t('swarmOut.ssh.certMissing'));
    const note = within(row('no-cert-box')).getByTestId('so-ssh-cert-missing').textContent ?? '';
    expect(note).toContain('needs the private network (an internal repository) or names it');
    expect(note).toContain('mwinit -o');
    expect(within(row('no-cert-box')).getByTestId('so-ssh-renew-go').getAttribute('title'))
      .toBe("ssh -t dev-dsk.example.com 'mwinit -o'");
    fireEvent.click(within(row('no-cert-box')).getByRole('button', { name: 'no-cert-box' }));
    const detail = within(row('no-cert-box')).getByTestId('so-ssh-blocked').textContent ?? '';
    expect(detail).toContain('never the SSH agent');
    expect(detail).toContain('other tasks still go there');
    expect(row('ok-box').dataset.tone).toBe('ok');
    expect(within(row('ok-box')).queryByTestId('so-ssh-renew-box')).toBeNull();
  });

  it('without a renew command, says to make the sign-in write a file', () => {
    const t = (k: string, o?: Record<string, unknown>) => i18n.t(k, o);
    const m = { ...MACHINES[1], config: { ...base.config, cert_renew_hint: '' } } as unknown as SshMachine;
    expect(sshTone(m, Date.now(), t)).toEqual({ tone: 'attention', word: i18n.t('swarmOut.ssh.certMissing') });
    expect(i18n.t('swarmOut.ssh.certMissingRenew')).toContain('to a file in ~/.ssh');
  });

  it('its place in the header is amber with the same word', async () => {
    const hive = (name: string, blocked: SwarmOutFleetHive['blocked']): SwarmOutFleetHive => ({
      name, status: 'running', region: 'us-east-1', version: '2.7.0', instance_type: null, reachable: true,
      streaming: 0, saturated: false, memory_percent: 10, carrier: 'ssh', cert_valid_until: null, blocked });
    render(<FleetPills fleet={{ running: 2, hives: [hive('ok-box', null), hive('no-cert-box', 'cert_missing')] }}
      failed={false} />);
    const places = await screen.findAllByTestId('so-fleet-place');
    expect(places.map((p) => p.dataset.tone)).toEqual(['ok', 'attention']);
    const pills = screen.getAllByTestId('so-fleet-pill');
    expect(pills.map((p) => p.getAttribute('title'))).toEqual([i18n.t('swarmOut.ssh.certMissing')]);
  });
});

describe('a certificate that ends within a few hours', () => {
  it('is said with the time left', async () => {
    render(<SshMachinesSection onError={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(3));
    expect(row('soon-box').dataset.tone).toBe('attention');
    const note = within(row('soon-box')).getByTestId('so-ssh-cert-soon').textContent ?? '';
    expect(note).toMatch(/in 2 h (9|10) min/);
    expect(note).toContain('mwinit -o');
  });

  it('moves the time left on while the page stays open', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      render(<SshMachinesSection onError={vi.fn()} />);
      await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(3));
      const before = within(row('soon-box')).getByTestId('so-ssh-cert-soon').textContent ?? '';
      await vi.advanceTimersByTimeAsync(30 * 60_000);
      const after = within(row('soon-box')).getByTestId('so-ssh-cert-soon').textContent ?? '';
      expect(before).toMatch(/in 2 h (9|10) min/);
      expect(after).toMatch(/in 1 h (39|40) min/);
      expect(mocks.list).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it('says so once a certificate enters the window while the page stays open', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    mocks.list.mockResolvedValue([{ ...base, id: 'm4', name: 'later-box', cert_valid_until: Date.now() / 1000 + 3 * 3600 + 120 }]);
    try {
      render(<SshMachinesSection onError={vi.fn()} />);
      await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(1));
      expect(within(row('later-box')).queryByTestId('so-ssh-cert-soon')).toBeNull();
      await vi.advanceTimersByTimeAsync(5 * 60_000);
      expect(within(row('later-box')).getByTestId('so-ssh-cert-soon').textContent).toMatch(/in 2 h 5\d min/);
      expect(mocks.list).toHaveBeenCalledTimes(1);
    } finally {
      vi.useRealTimers();
    }
  });

  it('counts the time left in hours and minutes', () => {
    const t = (k: string, o?: Record<string, unknown>) => i18n.t(k, o);
    const at = Date.now();
    expect(timeLeft(at / 1000 + 45 * 60, at, t)).toBe('45 min');
    expect(timeLeft(at / 1000 + 125 * 60, at, t)).toBe('2 h 5 min');
    expect(timeLeft(at / 1000 + 10, at, t)).toBe('1 min');
    expect(timeLeft(at / 1000 + 120 * 60 + 5, at, t)).toBe('2 h');
  });
});
