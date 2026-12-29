/**
 * An SSH machine's certificate and its restart, as the settings list says them (design
 * docs/design/2026-12-14-persistent-ssh-machine-hive.md §3 E, F): a machine whose certificate
 * files are there but none can be read (backend ``cert_unreadable``), a machine whose
 * certificate ends within a few hours (CERT_SOON_S), and a machine whose stopped Hive the Host is
 * starting again (status ``restarting``).
 *
 * Questions: (1) is a machine with an unreadable certificate red with its own word, does its
 * strip say what is wrong and that it is renewed on the machine, and does it offer no Update (an
 * update does not renew a certificate); (2) does a certificate ending within the hour turn the
 * row amber with the time and the renew command, while one ending later says nothing; (3) is a
 * restarting machine a change under way, in its own word, and its header place red when its
 * certificate cannot be read?
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';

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

import { SshMachinesSection } from '../home/settings/SshMachines';
import { forgetSettingsForTests } from '../home/settings/data';
import { sshTone, certEndsSoon, machineCounts } from '../home/settings/machineState';
import { Machines } from '../home/FirstLine';
import type { SshMachine } from '../../../services/hive';
import type { SwarmOutFleetHive } from '../../../services/swarmOut';
import i18n from '../../../i18n';

const now = Date.now() / 1000;
const base = {
  version: '2.7.0', instance_type: 'x86_64 · 4 vCPU · 15 GB', error_message: null, tunnel_error: '',
  cert_valid_until: now + 6 * 3600, free_gb: 40, restarts: 0, blocked: null, reachable: true, status: 'running',
  config: { ssh_host: 'dev-dsk.example.com', reaches_private: true, general_tasks: true, mounts: ['/workplace'],
    mounts_auto: true, identity: 'rolesanywhere', not_after: now + 20 * 86400, renew_error: null },
};
const MACHINES = [
  { ...base, id: 'm1', name: 'ok-box' },
  { ...base, id: 'm2', name: 'bad-cert-box', blocked: 'cert_unreadable' },
  { ...base, id: 'm3', name: 'soon-box', cert_valid_until: now + 20 * 60 },
  { ...base, id: 'm4', name: 'restart-box', status: 'restarting', reachable: null },
];

beforeEach(() => {
  forgetSettingsForTests();
  mocks.list.mockReset();
  mocks.list.mockResolvedValue(MACHINES);
});

const row = (name: string) => screen.getAllByTestId('so-ssh-row').find((r) => r.textContent?.includes(name))!;

describe("an SSH machine's certificate and restart", () => {
  it('an unreadable certificate blocks the machine, says what to do, and offers no update', async () => {
    render(<SshMachinesSection onError={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(4));
    expect(row('bad-cert-box').dataset.tone).toBe('error');
    expect(row('bad-cert-box').textContent).toContain(i18n.t('swarmOut.ssh.certUnreadable'));
    expect(within(row('bad-cert-box')).queryByTestId('so-ssh-update')).toBeNull();
    expect(within(row('bad-cert-box')).queryByTestId('so-ssh-detail')).toBeNull();   // its strip, with the drawer closed
    const detail = within(row('bad-cert-box')).getByTestId('so-ssh-blocked').textContent ?? '';
    expect(detail).toContain('empty or damaged');
    expect(detail).toContain('Renew it on the machine');
  });

  it('a certificate the app renews itself asks nothing of the person on the machine', async () => {
    mocks.list.mockResolvedValue([
      { ...base, id: 'm5', name: 'ended-box', cert_valid_until: now - 60, renews_itself: true },
      { ...base, id: 'm6', name: 'ending-box', cert_valid_until: now + 20 * 60, renews_itself: true },
      { ...base, id: 'm7', name: 'by-hand-box', cert_valid_until: now - 60, renews_itself: false },
    ]);
    render(<SshMachinesSection onError={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(3));
    expect(within(row('ended-box')).getByTestId('so-ssh-renew').textContent).toContain('nothing to do on the machine');
    expect(within(row('ended-box')).queryByTestId('so-ssh-renew-go')).toBeNull();
    expect(row('ending-box').dataset.tone).toBe('ok');
    expect(within(row('ending-box')).queryByTestId('so-ssh-cert-soon')).toBeNull();
    expect(within(row('by-hand-box')).getByTestId('so-ssh-renew-go')).toBeTruthy();
  });

  it('a certificate ending within the hour is said with its time and how to renew it', async () => {
    render(<SshMachinesSection onError={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(4));
    expect(row('soon-box').dataset.tone).toBe('attention');
    const note = within(row('soon-box')).getByTestId('so-ssh-cert-soon').textContent ?? '';
    expect(note).toContain('renew it on the machine');
    expect(within(row('soon-box')).getByTestId('so-ssh-renew-go')).toBeTruthy();
    expect(row('ok-box').dataset.tone).toBe('ok');
    expect(within(row('ok-box')).queryByTestId('so-ssh-cert-soon')).toBeNull();
    const m = (x: Partial<SshMachine>) => ({ ...MACHINES[0], ...x }) as unknown as SshMachine;
    expect(certEndsSoon(m({ cert_valid_until: now + 179 * 60 }), Date.now())).toBe(true);
    expect(certEndsSoon(m({ cert_valid_until: now + 181 * 60 }), Date.now())).toBe(false);
    expect(certEndsSoon(m({ cert_valid_until: now - 60 }), Date.now())).toBe(false);   // ended: said as expired
  });

  it('a machine whose certificate ends within the hour still counts as ready on top', () => {
    const t = (k: string) => i18n.t(k);
    const soon = { ...MACHINES[2] } as unknown as SshMachine;
    expect(machineCounts([], [soon], null, Date.now(), t).ready).toBe(1);
  });

  it('a machine whose Hive is being started again is a change under way, and the Runs view says the certificate', async () => {
    const t = (k: string) => i18n.t(k);
    const m = (x: Partial<SshMachine>) => ({ ...MACHINES[0], ...x }) as unknown as SshMachine;
    const restarting = sshTone(m({ status: 'restarting', reachable: null }), Date.now(), t);
    expect(restarting.tone).toBe('attention');
    expect(restarting.word).toBe(i18n.t('swarmOut.hiveStatus.restarting'));
    expect(restarting.word).not.toBe('restarting');
    const hive = (name: string, blocked: SwarmOutFleetHive['blocked']): SwarmOutFleetHive => ({
      name, status: 'running', region: 'us-east-1', version: '2.7.0', instance_type: null, reachable: true,
      streaming: 0, saturated: false, memory_percent: 10, carrier: 'ssh', cert_valid_until: null, blocked });
    render(<Machines fleet={{ running: 2, hives: [hive('ok-box', null), hive('bad-cert-box', 'cert_unreadable')] }}
      failed={false} />);
    // the one that can take work is not listed
    const places = await screen.findAllByTestId('sh-blocked-place');
    expect(places.map((p) => p.dataset.tone)).toEqual(['error']);
    [i18n.t('swarmOut.ssh.certUnreadable')].forEach((word, i) => expect(places[i].textContent).toContain(word));
  });
});
