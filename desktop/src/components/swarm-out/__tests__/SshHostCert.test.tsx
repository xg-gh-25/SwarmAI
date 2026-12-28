/**
 * Swarm Out › settings › an SSH machine whose login certificate on THIS computer ended
 * (SshMachinesSection, hostCertEnded; GET /api/hive/ssh host_cert_valid_until).
 *
 * Questions: (1) while this computer's certificate has ended and the machine does not answer,
 * does the row say so (its state and a note with the time, without opening it), with no sign-in
 * command to set or run, and are the rows read again until the machine answers; (2) within an
 * hour of the end, while the machine answers, is there a warning, and nothing when the end is
 * far or the machine answers past an old certificate?
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import i18n from '../../../i18n';

const mocks = { list: vi.fn() };
vi.mock('../../../services/hive', async (orig) => ({
  ...(await orig<typeof import('../../../services/hive')>()),
  hiveService: {
    listSsh: (...a: unknown[]) => mocks.list(...a), setSshOptions: vi.fn(),
    addSsh: vi.fn(), retrySsh: vi.fn(), removeSsh: vi.fn(),
  },
}));
vi.mock('../../settings/HiveBrains', () => ({ HiveBrains: () => null }));
vi.mock('../../../services/tauri', () => ({ isDesktop: () => true }));

import { SshMachinesSection } from '../home/settings/SshMachines';
import { forgetSettingsForTests } from '../home/settings/data';

const now = Date.now() / 1000;
const machine = (over: Record<string, unknown> = {}, config: Record<string, unknown> = {}) => ({
  id: 'm1', name: 'dev-dsk', status: 'running', version: '2.6.0', instance_type: 'ssh', error_message: null,
  reachable: false, cert_valid_until: null, tunnel_error: 'Permission denied (publickey).',
  host_cert_valid_until: now - 6 * 3600,
  config: { ssh_host: 'dev-dsk.example.com', reaches_private: true, general_tasks: true, mounts: [], mounts_auto: true,
    identity: 'rolesanywhere', not_after: now + 86400,
    renew_error: null, ...config },
  ...over,
});

beforeEach(async () => {
  forgetSettingsForTests();
  mocks.list.mockReset();
  await i18n.changeLanguage('en');
});

describe('this computer\'s SSH certificate', () => {
  it('an expired computer certificate is named, asks for no command, and the rows are read again', async () => {
    mocks.list.mockResolvedValue([machine()]);
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      render(<SshMachinesSection onError={vi.fn()} />);
      const row = await screen.findByTestId('so-ssh-row');
      expect(within(row).getByTestId('so-ssh-state')).toHaveTextContent("this computer's certificate expired");
      expect(row.dataset.tone).toBe('error');
      const strip = within(row).getByTestId('so-ssh-host-cert');
      expect(strip).toHaveTextContent('Renew it on this computer');
      expect(within(strip).queryAllByRole('textbox')).toHaveLength(0);
      expect(within(strip).queryAllByRole('button')).toHaveLength(0);
      await vi.advanceTimersByTimeAsync(11_000);
      expect(mocks.list.mock.calls.length).toBeGreaterThan(1);
    } finally { vi.useRealTimers(); }
  });

  it('another outage, or a machine not probed yet, is not blamed on the certificate', async () => {
    mocks.list.mockResolvedValue([
      machine({ id: 'a', name: 'down-box', tunnel_error: 'connect to host dev-dsk port 22: Connection refused' }),
      machine({ id: 'b', name: 'new-box', reachable: null, tunnel_error: '' }),
    ]);
    render(<SshMachinesSection onError={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(2));
    for (const row of screen.getAllByTestId('so-ssh-row')) {
      expect(within(row).queryByTestId('so-ssh-host-cert')).toBeNull();
      expect(within(row).getByTestId('so-ssh-state')).not.toHaveTextContent("this computer's certificate");
    }
  });

  // the backend's error line (core/carriers/ssh_tunnel.error_line) for ssh's refusal with
  // OpenSSH 10's post-quantum advisory block before it and after it: the same line both times
  it.each(['advisory block first', 'advisory block last'])('the row reads the same for the refusal picked from either order (%s)', async () => {
    mocks.list.mockResolvedValue([machine({ tunnel_error: 'gawan@dev-dsk.example.com: Permission denied (publickey).' })]);
    render(<SshMachinesSection onError={vi.fn()} />);
    const row = await screen.findByTestId('so-ssh-row');
    expect(within(row).getByTestId('so-ssh-state')).toHaveTextContent("this computer's certificate expired");
  });

  it('an advisory line alone is never blamed on the certificate', async () => {
    mocks.list.mockResolvedValue([machine({ tunnel_error: '** The server may need to be upgraded. See https://openssh.com/pq.html' })]);
    render(<SshMachinesSection onError={vi.fn()} />);
    const row = await screen.findByTestId('so-ssh-row');
    expect(within(row).getByTestId('so-ssh-state')).toHaveTextContent('Unreachable');
  });

  it('the renew texts name no vendor login tool', () => {
    for (const lng of ['en', 'zh']) {
      const ssh = JSON.stringify(i18n.getResourceBundle(lng, 'translation')?.swarmOut?.ssh ?? {});
      expect(ssh.length).toBeGreaterThan(100);
      expect(ssh).not.toMatch(/mwinit|midway|amazon|isengard/i);
    }
  });

  it('within an hour of the end, a warning', async () => {
    mocks.list.mockResolvedValue([
      machine({ id: 'a', name: 'soon-box', reachable: true, tunnel_error: '', host_cert_valid_until: now + 20 * 60 }),
      machine({ id: 'b', name: 'far-box', reachable: true, tunnel_error: '', host_cert_valid_until: now + 6 * 3600 }),
      // answers although this computer's old certificate ended: it logs in some other way
      machine({ id: 'c', name: 'key-box', reachable: true, tunnel_error: '', host_cert_valid_until: now - 3600 }),
    ]);
    render(<SshMachinesSection onError={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(3));
    const rows = screen.getAllByTestId('so-ssh-row');
    const by = (n: string) => rows.find((r) => r.textContent?.includes(n))!;
    expect(within(by('soon-box')).getByTestId('so-ssh-host-cert-note')).toHaveTextContent('ends at');
    expect(within(by('far-box')).queryByTestId('so-ssh-host-cert')).toBeNull();
    expect(within(by('key-box')).queryByTestId('so-ssh-host-cert')).toBeNull();
    expect(by('key-box').dataset.tone).toBe('ok');
  });
});
