/**
 * A Hive's process table on its settings row (backend core/hive_pids.summary: the `pids` of an SSH
 * machine's row and of the fleet's row for an EC2 Hive), and a Hive heading for PID exhaustion
 * (`blocked: 'pid_exhaustion'`) marked on its row and on its place in the Swarm Out header.
 *
 * Questions: (1) does an opened drawer say its processes, zombies and PIDs in use of the limit;
 * (2) is a degraded SSH machine red with its own word, with no Update button (Swarm restarts it)
 * and, in its attention strip, the numbers and what Swarm does, or that Swarm does not restart it again once its
 * count is spent, when it does again; (3) is a degraded EC2 Hive red with the same word and its numbers; (4) is its
 * header place red with that word; (5) does the line read in Chinese too?
 */
import { describe, it, expect, vi, beforeEach, afterAll } from 'vitest';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';

const mocks = { list: vi.fn(), instances: vi.fn(), get: vi.fn(), elastic: vi.fn() };
vi.mock('../../../services/hive', async (orig) => ({
  ...(await orig<typeof import('../../../services/hive')>()),
  hiveService: {
    listSsh: (...a: unknown[]) => mocks.list(...a), addSsh: vi.fn(), retrySsh: vi.fn(), setSshOptions: vi.fn(),
    removeSsh: vi.fn(), updateSsh: vi.fn(), listInstances: (...a: unknown[]) => mocks.instances(...a),
    listAccounts: vi.fn(async () => []), setIdleStop: vi.fn(), deleteInstance: vi.fn(), retryInstance: vi.fn(),
    stopInstance: vi.fn(), startInstance: vi.fn(), listAccess: vi.fn(async () => []), addAccess: vi.fn(),
    revokeAccess: vi.fn(), rotateHostKey: vi.fn(), brainStatus: vi.fn(() => new Promise(() => {})),
  },
}));
vi.mock('../../settings/HiveBrains', () => ({ HiveBrains: () => null }));
vi.mock('../../../services/tauri', () => ({ isDesktop: () => true }));
vi.mock('../../../services/awsAccount', () => ({
  awsAccountService: {
    get: (...a: unknown[]) => mocks.get(...a), elasticStatus: (...a: unknown[]) => mocks.elastic(...a),
    setElasticStandby: vi.fn(), setFleet: vi.fn(), createDefaultVpc: vi.fn(), permissionTemplate: vi.fn(), check: vi.fn(),
  },
  problemOf: (e: unknown) => ({ kind: 'error', message: String(e) }),
}));
vi.mock('../../../services/settings', () => ({
  settingsService: { getAPIConfiguration: vi.fn(async () => ({ hiveIdleStopMinutes: 120 })), updateAPIConfiguration: vi.fn() },
}));
vi.mock('../../awsAccount/ConnectAccount', () => ({ default: () => null }));

import { SshMachinesSection, SwarmOutSettings, forgetSettingsForTests, pidsLine } from '../SwarmOutSettings';
import { FleetPills } from '../FleetPills';
import type { HivePids, SwarmOutFleetHive } from '../../../services/swarmOut';
import i18n from '../../../i18n';

const now = Date.now() / 1000;
const steady: HivePids = {
  processes: 450, zombies: 2, threads: 900, pid_max: 32768, pids_max: null, pids_current: null, in_use: 900,
  limit: 32768, read_at: now, pids_per_h: 3, zombies_per_h: 0, hours_left: null, degraded: null, recycles: 0, recycles_left: 2,
  recycle_again_at: null,
};
const growing: HivePids = { ...steady, processes: 13_000, zombies: 12_568, threads: 13_400, in_use: 13_400,
  zombies_per_h: 1_900, pids_per_h: 1_900, hours_left: 10.2, degraded: 'zombies_growing' };
const base = {
  version: '2.7.0', instance_type: 'x86_64', error_message: null, tunnel_error: '', cert_valid_until: now + 6 * 3600,
  free_gb: 40, restarts: 0, blocked: null, reachable: true, status: 'running',
  config: { ssh_host: 'dev-dsk.example.com', reaches_private: true, general_tasks: true, mounts: [], mounts_auto: true,
    cert_renew_hint: '', identity: 'rolesanywhere', not_after: now + 20 * 86400, renew_error: null },
};

beforeEach(async () => {
  forgetSettingsForTests();
  for (const m of Object.values(mocks)) m.mockReset();
  mocks.list.mockResolvedValue([
    { ...base, id: 'm1', name: 'ok-box', pids: steady },
    { ...base, id: 'm2', name: 'leak-box', blocked: 'pid_exhaustion', pids: growing },
    { ...base, id: 'm3', name: 'spent-box', blocked: 'pid_exhaustion', pids: { ...growing, recycles: 2, recycles_left: 0, recycle_again_at: now + 3600 } },
  ]);
  mocks.instances.mockResolvedValue([]);
  mocks.get.mockResolvedValue({ state: 'connected', account: { account_id: '444455556666', region: 'us-east-1' },
    hive: { state: 'available', counted: 1, instance_type: 'm7g.xlarge', region: 'us-east-1', prices: {} } });
  mocks.elastic.mockResolvedValue({ host_version: '2.7.0', can_enable: true, reason: null, standby: false, standby_last: null, size: null, hives: [] });
  await i18n.changeLanguage('en');
});
afterAll(async () => { await i18n.changeLanguage('en'); });

const sshRow = (name: string) => screen.getAllByTestId('so-ssh-row').find((r) => r.textContent?.includes(name))!;

describe("a Hive's process table on its row", () => {
  it('an SSH machine says its numbers, and one heading for PID exhaustion is red with what Swarm does', async () => {
    render(<SshMachinesSection onError={vi.fn()} />);
    await waitFor(() => expect(screen.getAllByTestId('so-ssh-row')).toHaveLength(3));
    expect(sshRow('ok-box').dataset.tone).toBe('ok');
    fireEvent.click(within(sshRow('ok-box')).getByTestId('so-ssh-toggle'));
    expect(within(sshRow('ok-box')).getByTestId('so-hive-pids-line').textContent)
      .toBe('450 processes · 2 ended but not cleared · 900 of 32,768 process slots in use');
    expect(within(sshRow('ok-box')).queryByTestId('so-hive-pids-degraded')).toBeNull();

    expect(sshRow('leak-box').dataset.tone).toBe('error');
    expect(sshRow('leak-box').textContent).toContain('running out of process slots');
    expect(within(sshRow('leak-box')).queryByTestId('so-ssh-update')).toBeNull();
    expect(within(sshRow('leak-box')).queryByTestId('so-ssh-detail')).toBeNull();   // its strip, with the drawer closed
    const why = within(sshRow('leak-box')).getByTestId('so-hive-pids-degraded').textContent ?? '';
    expect(why).toContain('12,568 now, +1,900 an hour');
    expect(why).toContain('restarts it as soon as it holds no task');
    expect(within(sshRow('leak-box')).queryByTestId('so-ssh-blocked')).toBeNull();

    expect(within(sshRow('spent-box')).queryByTestId('so-ssh-detail')).toBeNull();   // its strip, with the drawer closed
    expect(within(sshRow('spent-box')).getByTestId('so-hive-pids-degraded').textContent)
      .toContain('restarted it 2 times in the last day and restarts it again from ');
  });

  it('an EC2 Hive heading for PID exhaustion is red with its numbers', async () => {
    mocks.list.mockResolvedValue([]);
    mocks.instances.mockResolvedValue([{
      id: 'h1', name: 'worker-1', ownerName: null, hiveType: 'my', accountRef: 'swarmai', region: 'us-east-1',
      instanceType: 'm7g.xlarge', ec2InstanceId: 'i-1', ec2PublicIp: null, elasticIpAllocId: null, securityGroupId: null,
      iamRoleName: null, cloudfrontDistId: null, cloudfrontDomain: 'd.cloudfront.net', s3Bucket: null, authUser: 'admin',
      status: 'running', version: '2.7.0', errorMessage: null, createdAt: 't', updatedAt: 't', idleStopMinutes: null,
      idleStopEffective: 120, idleStopSettable: true,
    }]);
    const fleet = { running: 1, hives: [{ name: 'worker-1', status: 'running', region: 'us-east-1', version: '2.7.0',
      instance_type: null, reachable: true, streaming: 0, saturated: false, memory_percent: 10, carrier: 'ec2' as const,
      blocked: 'pid_exhaustion' as const, pids: { ...growing, degraded: 'pids_running_out' as const, hours_left: 2.5 } }] };
    render(<SwarmOutSettings fleet={fleet} />);
    const row = await screen.findByTestId('so-hive-row');
    expect(row.dataset.tone).toBe('error');
    expect(within(row).getByTestId('so-hive-state').textContent).toBe('running out of process slots');
    // why it takes no task is its attention strip, shown without opening the drawer
    expect(within(row).getByTestId('so-attention')).toBeInTheDocument();
    expect(within(row).getByTestId('so-hive-pids-degraded').textContent)
      .toContain('13,400 of 32,768 in use, gone in about 2.5 h at this rate');
    expect(within(row).queryByTestId('so-hive-pids-line')).toBeNull();          // the numbers: in the drawer
    fireEvent.click(within(row).getByTestId('so-hive-toggle'));
    expect(within(row).getByTestId('so-hive-pids-line').textContent).toContain('12,568 ended but not cleared');
  });

  it('its place in the header is red with the same word', async () => {
    const hive = (name: string, blocked: SwarmOutFleetHive['blocked'], carrier: 'ec2' | 'ssh'): SwarmOutFleetHive => ({
      name, status: 'running', region: 'us-east-1', version: '2.7.0', instance_type: null, reachable: true,
      streaming: 0, saturated: false, memory_percent: 10, carrier, cert_valid_until: null, blocked });
    render(<FleetPills fleet={{ running: 3, hives: [hive('a', null, 'ec2'), hive('b', 'pid_exhaustion', 'ec2'),
      hive('c', 'pid_exhaustion', 'ssh')] }} failed={false} />);
    // every place in the header's list; the two that take no task are pills of their own
    const places = await screen.findAllByTestId('so-fleet-place');
    expect(places.map((p) => p.dataset.tone)).toEqual(['ok', 'error', 'error']);
    const pills = screen.getAllByTestId('so-fleet-pill');
    expect(pills.map((p) => p.getAttribute('title'))).toEqual(['running out of process slots', 'running out of process slots']);
  });

  it('reads in Chinese too', async () => {
    await i18n.changeLanguage('zh');
    const t = (k: string, o?: Record<string, unknown>) => i18n.t(k, o) as string;
    expect(pidsLine(steady, t)).toBe('450 个进程 · 2 个已结束但没清掉 · 进程名额已用 900 / 32,768');
    expect(pidsLine({ ...steady, limit: null }, t)).toContain('上限未知');
  });
});
