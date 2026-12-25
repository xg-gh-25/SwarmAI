/**
 * An SSH machine that cannot keep a task (backend core/carriers/ssh health_reason: its disk
 * nearly full, or its Hive restarting in a loop) says so on its row, the way an expired
 * certificate does: in the settings list (../SwarmOutSettings SshMachinesSection, with what to do
 * in its attention strip) and on its place in the Swarm Out header (../FleetPills).
 *
 * Questions: (1) is each such machine red with its own word, does its strip say how much
 * disk is free (and that an update clears the Hive's build cache) or how often the Hive
 * restarted, and does its Update now button start the machine's update; (2) is the reason said before "unreachable", which it explains; (3) is a machine
 * with nothing wrong still green, and is its place in the header red with the same word?
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor, within, cleanup } from '@testing-library/react';

const mocks = { list: vi.fn(), update: vi.fn() };
vi.mock('../../../services/hive', async (orig) => ({
  ...(await orig<typeof import('../../../services/hive')>()),
  hiveService: {
    listSsh: (...a: unknown[]) => mocks.list(...a), addSsh: vi.fn(), retrySsh: vi.fn(),
    setSshOptions: vi.fn(), removeSsh: vi.fn(), updateSsh: (...a: unknown[]) => mocks.update(...a),
  },
}));
vi.mock('../../settings/HiveBrains', () => ({ HiveBrains: () => null }));
vi.mock('../../../services/tauri', () => ({ isDesktop: () => true }));
vi.mock('../../../services/awsAccount', () => ({ awsAccountService: { get: vi.fn(async () => ({ hive: null })) } }));

import { SshMachinesSection, forgetSettingsForTests, sshTone } from '../SwarmOutSettings';
import { FleetPills } from '../FleetPills';
import type { SshMachine } from '../../../services/hive';
import type { SwarmOutFleetHive } from '../../../services/swarmOut';
import i18n from '../../../i18n';

const now = Date.now() / 1000;
const base = {
  version: '2.7.0', instance_type: 'x86_64 · 4 vCPU · 15 GB', error_message: null, tunnel_error: '',
  cert_valid_until: now + 6 * 3600, free_gb: 40, restarts: 0, blocked: null,
  config: { ssh_host: 'dev-dsk.example.com', reaches_private: true, general_tasks: true, mounts: ['/workplace'],
    mounts_auto: true, cert_renew_hint: '', identity: 'rolesanywhere', not_after: now + 20 * 86400, renew_error: null },
};
const MACHINES = [
  { ...base, id: 'm1', name: 'ok-box', status: 'running', reachable: true },
  { ...base, id: 'm2', name: 'full-box', status: 'running', reachable: false, blocked: 'disk_full', free_gb: 0,
    tunnel_error: '' },
  { ...base, id: 'm3', name: 'loop-box', status: 'running', reachable: true, blocked: 'crash_loop', restarts: 5 },
];

beforeEach(() => {
  forgetSettingsForTests();
  mocks.list.mockReset();
  mocks.list.mockResolvedValue(MACHINES);
  mocks.update.mockReset();
  mocks.update.mockResolvedValue(undefined);
});

const row = (name: string) => screen.getAllByTestId('so-ssh-row').find((r) => r.textContent?.includes(name))!;

describe('an SSH machine that cannot keep a task', () => {
  it('says why on its card, and what to do in its strip', async () => {
    render(<SshMachinesSection onError={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(3));
    expect(row('ok-box').dataset.tone).toBe('ok');
    expect(within(row('ok-box')).queryByTestId('so-ssh-blocked')).toBeNull();
    expect(row('full-box').dataset.tone).toBe('error');
    expect(row('full-box').textContent).toContain('disk nearly full');
    expect(row('full-box').textContent).not.toContain('Unreachable');
    expect(within(row('full-box')).queryByTestId('so-ssh-detail')).toBeNull();   // its strip, with the drawer closed
    const full = within(row('full-box')).getByTestId('so-ssh-blocked').textContent ?? '';
    expect(full).toContain('Only 0 GB free');
    expect(full).toContain("clears the Hive's build cache");
    // what clears it is one click away: an update, which removes the Hive's build cache first
    expect(within(row('ok-box')).queryByTestId('so-ssh-update')).toBeNull();
    fireEvent.click(within(row('full-box')).getByTestId('so-ssh-update'));
    await waitFor(() => expect(mocks.update).toHaveBeenCalledWith('m2'));
    expect(row('loop-box').dataset.tone).toBe('error');
    expect(row('loop-box').textContent).toContain('Hive keeps restarting');
    expect(within(row('loop-box')).queryByTestId('so-ssh-detail')).toBeNull();   // its strip, with the drawer closed
    expect(within(row('loop-box')).getByTestId('so-ssh-blocked').textContent).toContain('5 restarts');
  });

  it('the reason comes before an expired certificate and before unreachable', () => {
    const t = (k: string) => i18n.t(k);
    const m = (x: Partial<SshMachine>) => ({ ...MACHINES[0], ...x }) as unknown as SshMachine;
    expect(sshTone(m({ blocked: 'disk_full', reachable: false, cert_valid_until: now - 60 }), Date.now(), t).word)
      .toBe(i18n.t('swarmOut.ssh.diskFull'));
    expect(sshTone(m({ blocked: 'crash_loop', reachable: false }), Date.now(), t).word).toBe(i18n.t('swarmOut.ssh.crashLoop'));
    expect(sshTone(m({ blocked: null, reachable: false }), Date.now(), t).word).toBe(i18n.t('swarmOut.fleet.unreachable'));
  });

  it('its place in the header is red with the same word', async () => {
    const hive = (name: string, blocked: SwarmOutFleetHive['blocked']): SwarmOutFleetHive => ({
      name, status: 'running', region: 'us-east-1', version: '2.7.0', instance_type: null, reachable: true,
      streaming: 0, saturated: false, memory_percent: 10, carrier: 'ssh', cert_valid_until: null, blocked });
    render(<FleetPills fleet={{ running: 3, hives: [hive('ok-box', null), hive('full-box', 'disk_full'), hive('loop-box', 'crash_loop')] }}
      failed={false} />);
    // every place in the header's list; the two that take no task are pills of their own
    const places = await screen.findAllByTestId('so-fleet-place');
    expect(places.map((p) => p.dataset.tone)).toEqual(['ok', 'error', 'error']);
    const pills = screen.getAllByTestId('so-fleet-pill');
    expect(pills.map((p) => p.getAttribute('title'))).toEqual([i18n.t('swarmOut.ssh.diskFull'), i18n.t('swarmOut.ssh.crashLoop')]);
  });
});

describe('an SSH machine whose Hive is silent after a failed update', () => {
  it('says why in its strip, with the update again; one whose connection is down does not', async () => {
    const why = 'update to v2.7.1 failed: ...; update the machine again (Swarm Out settings) to go on';
    mocks.list.mockResolvedValue([
      { ...base, id: 'm5', name: 'back-box', status: 'running', reachable: false, error_message: why },
      { ...base, id: 'm6', name: 'off-box', status: 'running', reachable: false, error_message: why, tunnel_error: 'timed out' },
    ]);
    render(<SshMachinesSection onError={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(2));
    expect(within(row('off-box')).queryByTestId('so-ssh-update')).toBeNull();
    expect(within(row('back-box')).queryByTestId('so-ssh-detail')).toBeNull();   // its strip, with the drawer closed
    expect(within(row('back-box')).getByTestId('so-ssh-update-failed').textContent).toBe(why);
    fireEvent.click(within(row('back-box')).getByTestId('so-ssh-update'));
    await waitFor(() => expect(mocks.update).toHaveBeenCalledWith('m5'));
  });

  it('one that restarts in a loop because of it says why in the loop strip', async () => {
    const why = 'update to v2.7.1 failed: ...; update the machine again (Swarm Out settings) to go on';
    mocks.list.mockResolvedValue([{ ...base, id: 'm7', name: 'loop-box', status: 'running', reachable: false,
      blocked: 'crash_loop', restarts: 9, error_message: why }]);
    render(<SshMachinesSection onError={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(1));
    expect(within(row('loop-box')).queryByTestId('so-ssh-detail')).toBeNull();
    expect(within(row('loop-box')).getByTestId('so-ssh-update-failed').textContent).toBe(why);
    fireEvent.click(within(row('loop-box')).getByTestId('so-ssh-update'));
    await waitFor(() => expect(mocks.update).toHaveBeenCalledWith('m7'));
  });
});

describe('an SSH machine whose sign-in for private work lapsed', () => {
  // its sign-in check failed (backend core/carriers/ssh signin_reason): it keeps only private and
  // named tasks away, so it is attention, not error, and the note says general tasks still go there
  it('says so on its row and in the header, as attention', async () => {
    mocks.list.mockResolvedValue([{ ...base, id: 'm4', name: 'signin-box', status: 'running', reachable: true,
      blocked: 'signin_expired' }]);
    render(<SshMachinesSection onError={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(1));
    expect(row('signin-box').dataset.tone).toBe('attention');
    expect(row('signin-box').textContent).toContain(i18n.t('swarmOut.ssh.signinExpired'));
    expect(within(row('signin-box')).queryByTestId('so-ssh-detail')).toBeNull();   // its strip, with the drawer closed
    const note = within(row('signin-box')).getByTestId('so-ssh-blocked').textContent ?? '';
    expect(note).toContain('other tasks still go there');
    expect(note).toContain('Sign in again on the machine');
    const t = (k: string) => i18n.t(k);
    const m = (x: Partial<SshMachine>) => ({ ...MACHINES[0], ...x }) as unknown as SshMachine;
    // a machine that does not answer says so first: the sign-in is not what keeps it away then
    expect(sshTone(m({ blocked: 'signin_expired', reachable: false }), Date.now(), t).word)
      .toBe(i18n.t('swarmOut.fleet.unreachable'));
    cleanup();
    render(<FleetPills fleet={{ running: 1, hives: [{ name: 'signin-box', status: 'running', region: 'us-east-1',
      version: '2.7.0', instance_type: null, reachable: true, streaming: 0, saturated: false, memory_percent: 10,
      carrier: 'ssh', cert_valid_until: null, blocked: 'signin_expired' }] }} failed={false} />);
    const [pill] = await screen.findAllByTestId('so-fleet-pill');
    expect(pill.dataset.tone).toBe('attention');
    expect(pill.getAttribute('title')).toBe(i18n.t('swarmOut.ssh.signinExpired'));
  });
});
